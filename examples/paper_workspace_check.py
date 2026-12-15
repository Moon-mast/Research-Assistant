"""PDF import, evidence validation, generation, QA and persistence regressions."""
import copy
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen
from urllib.error import HTTPError

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(Path(__file__).resolve().parent))
from paper_fixture import create_pdf, extraction, model_answer
from assistant_web import Bridge
from harness.desktop import DesktopStore
from harness.paper_workspace import validate_evidence, merge_extraction


class PaperCheck(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=ROOT/'build');self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.file=self.root/'paper.pdf';create_pdf(self.file)
        self.b=Bridge(DesktopStore(self.root/'state'));self.addCleanup(self.b._shutdown)
        imported=self.b.paper_import(str(self.file));self.assertTrue(imported['ok'],imported);self.ident=imported['id']

    def wait(self,job):
        end=time.monotonic()+8
        while time.monotonic()<end:
            row=self.b.paper_job(job)['job']
            if row['status'] not in ('running','cancelling'):return row
            time.sleep(.02)
        self.fail('paper job timed out')

    def generate(self):
        with patch.object(self.b,'_paper_json',side_effect=lambda prompt:__import__('json').loads(model_answer(prompt))):
            result=self.b.paper_generate(self.ident);self.assertTrue(result['ok'],result)
            job=self.wait(result['job_id']);self.assertEqual(job['status'],'completed',job)
        return self.b._paper_record(self.ident)

    def test_import_dedup_and_reader_range_and_path_guard(self):
        self.assertTrue(self.b.paper_import(str(self.file))['existing'])
        opened=self.b.paper_open(self.ident);self.assertEqual(opened['paper']['pages'],2)
        with urlopen(Request(opened['pdf_url'],headers={'Range':'bytes=0-7'})) as response:
            self.assertEqual(response.status,206);self.assertTrue(response.read().startswith(b'%PDF'))
        with self.assertRaises(HTTPError):urlopen(opened['pdf_url'].replace(self.ident+'.pdf','../settings.json'))
        self.assertFalse(self.b.paper_open('../settings')['ok'])

    def test_hallucinated_quotes_and_missing_endpoints_are_rejected(self):
        blocks={b['id']:b for b in self.b._paper_record(self.ident)['blocks']}
        self.assertEqual(validate_evidence([{'block_id':'p1b1','quote':'Invented result is 99 percent.'}],blocks),[])
        payload=extraction(list(blocks.values()));payload['nodes'][0]['evidence'][0]['quote']='fabricated quote'
        graph={'nodes':[],'edges':[]};rejected=merge_extraction(payload,blocks,graph)
        self.assertGreaterEqual(rejected,2);self.assertEqual(graph['edges'],[])

    def test_generation_summary_and_revision_conflict_and_restart(self):
        paper=self.generate();self.assertEqual(len(paper['graph']['nodes']),2)
        self.assertTrue(paper['graph']['summary']);node=paper['graph']['nodes'][0]
        result=self.b.paper_update_item(self.ident,'node',node['id'],{'label':'人工修正','verified':True},paper['revision'])
        self.assertTrue(result['ok'],result);self.assertTrue(result['paper']['graph']['summary_stale'])
        self.assertFalse(self.b.paper_update_item(self.ident,'node',node['id'],{'label':'stale'},paper['revision'])['ok'])
        other=Bridge(self.b.store);self.addCleanup(other._shutdown)
        self.assertEqual(other._paper_record(self.ident)['graph']['nodes'][0]['label'],'人工修正')

    def test_failed_regeneration_keeps_previous_graph(self):
        paper=self.generate();before=copy.deepcopy(paper['graph'])
        with patch.object(self.b,'_paper_json',side_effect=ValueError('invalid model JSON')):
            job=self.wait(self.b.paper_generate(self.ident)['job_id']);self.assertEqual(job['status'],'failed')
        self.assertEqual(self.b._paper_record(self.ident)['graph'],before)

    def test_cancel_waits_for_current_request_and_retains_old_graph(self):
        old=self.generate();entered,resume=threading.Event(),threading.Event()
        def slow(prompt):entered.set();resume.wait(5);return {'nodes':[],'edges':[]}
        with patch.object(self.b,'_paper_json',side_effect=slow):
            result=self.b.paper_generate(self.ident)
            try:
                self.assertTrue(entered.wait(3));self.assertTrue(self.b.paper_cancel(result['job_id'])['ok'])
                self.assertEqual(self.b.paper_job(result['job_id'])['job']['status'],'cancelling')
            finally:resume.set()
            self.assertEqual(self.wait(result['job_id'])['status'],'cancelled')
        self.assertEqual(self.b._paper_record(self.ident)['graph'],old['graph'])

    def test_empty_scanned_pdf_is_rejected_and_long_input_is_not_silently_truncated(self):
        from pypdf import PdfWriter
        blank=self.root/'blank.pdf';writer=PdfWriter();writer.add_blank_page(width=200,height=200)
        with blank.open('wb') as f:writer.write(f)
        self.assertIn('OCR',self.b.paper_import(str(blank))['msg'])
        record=self.b._paper_record(self.ident);record['blocks']=[{'id':str(i),'page':i+1,'text':'a'*7000} for i in range(25)]
        self.b._paper_save(record)
        self.assertFalse(self.b.paper_generate(self.ident)['ok'])

    def test_reopen_active_job_and_guard_duplicate_generation(self):
        entered,resume=threading.Event(),threading.Event()
        def slow(prompt):entered.set();resume.wait(5);return {'nodes':[],'edges':[]}
        with patch.object(self.b,'_paper_json',side_effect=slow):
            result=self.b.paper_generate(self.ident)
            try:
                self.assertTrue(entered.wait(3))
                self.assertEqual(self.b.paper_open(self.ident)['job_id'],result['job_id'])
                self.assertFalse(self.b.paper_generate(self.ident)['ok'])
                self.b.paper_cancel(result['job_id'])
            finally:resume.set()
            self.assertEqual(self.wait(result['job_id'])['status'],'cancelled')

    def test_question_rejects_missing_selection_without_model_request(self):
        self.generate()
        self.assertFalse(self.b.paper_question(self.ident,'explain','node','missing')['ok'])
        self.assertFalse(self.b.paper_question(self.ident,'explain','untrusted','id')['ok'])


if __name__=='__main__':unittest.main(verbosity=2)
