"""Offline restart and failure tests; all state lives in a disposable directory."""
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from assistant_web import Bridge
from harness.config import HarnessConfig
from harness.desktop import DesktopStore
from harness.research_checkpoint import ROOT as CACHE, digest
from paper_fixture import create_pdf, model_answer


class RecoveryCheck(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.restart()
        self.addCleanup(lambda: self.b._shutdown())
        create_pdf(self.root/'test.pdf')
        self.ident = self.b.paper_import(str(self.root/'test.pdf'))['id']
        self.ids = [self.ident]
        self.calls = []

    def restart(self):
        if hasattr(self, 'b'):
            self.b._shutdown()
        self.b = Bridge(DesktopStore(self.root/'state'))
        self.b.config = HarnessConfig(model='fixture', api_key='SECRET_TEST_KEY')

    def wait(self, started, graph=False):
        self.assertTrue(started['ok'], started)
        lookup = self.b.paper_job if graph else self.b.research_job
        end = time.monotonic()+10
        while time.monotonic()<end:
            job = lookup(started['job_id'])['job']
            json.dumps(job)
            if job['status'] not in ('running', 'cancelling'):
                return job
            time.sleep(.01)
        self.fail('task did not finish')

    def answer(self, prompt):
        self.calls.append(prompt)
        return json.loads(model_answer(prompt))

    def fail_second(self, prompt):
        if len(self.calls)==1:
            raise TimeoutError('fixture disconnected')
        return self.answer(prompt)

    def long_paper(self):
        row = self.b._paper_record(self.ident)
        # Use all sixteen sections without inventing page 3–16 in the two-page fixture.
        row['blocks'] = [dict(id=f'p{1+i//8}b{1+i%8}', text=f'Section {i+1}. '+'GraphWidget data. '*46,
                              page=1+i//8) for i in range(16)]
        self.b._paper_save(row)

    def test_graph_cache_revalidated_after_restart_and_no_secret(self):
        with patch.object(self.b, '_paper_json', side_effect=self.fail_second):
            failed = self.wait(self.b.paper_generate(self.ident), True)
        self.assertEqual(failed['status'], 'failed')
        self.assertIsNone(self.b._paper_record(self.ident)['graph'])
        for f in (self.b.store.root/CACHE).rglob('*.json'):
            self.assertNotIn('SECRET_TEST_KEY', f.read_text('utf8'))
        self.restart()
        item = self.b.paper_open(self.ident)['checkpoint']
        self.assertEqual(item['done'], 1)
        self.assertEqual(item['used'], 2)
        self.assertFalse(self.b._paper_jobs)
        with patch.object(self.b, '_paper_json', side_effect=self.answer):
            job = self.wait(self.b.research_resume(item['id']), True)
        self.assertEqual(job['status'], 'completed', job)
        self.assertEqual(job['cache_hits'], 1)
        self.assertEqual(job['request_budget']['used'], 3)
        self.assertIn('整体总结', self.calls[-1])
        self.assertIsNone(self.b.paper_open(self.ident)['checkpoint'])

    def test_bad_part_recomputed_and_config_guarded(self):
        self.long_paper()
        with patch.object(self.b, '_paper_json', side_effect=self.fail_second):
            failed = self.wait(self.b.research_run('summary',self.ids))
        self.assertEqual(failed['status'], 'failed')
        ident = failed['checkpoint_id']
        self.b.config.model = 'changed'
        self.assertFalse(self.b.research_resume(ident)['ok'])
        self.b.config.model = 'fixture'
        folder = self.b.store.root/CACHE/ident
        part = next(p for p in folder.glob('*.json') if p.name!='state.json')
        part.write_text('{bad', encoding='utf8')
        with patch.object(self.b,'_paper_json',side_effect=self.answer):
            job = self.wait(self.b.research_resume(ident))
        self.assertEqual(job['status'], 'completed',job)
        self.assertEqual(self.calls[0], self.calls[1])
        self.assertEqual(job['cache_hits'],0)

    def test_invalid_manifests_do_not_block_startup_or_reset_budget(self):
        with patch.object(self.b, '_paper_json', side_effect=self.fail_second):
            failed = self.wait(self.b.paper_generate(self.ident), True)
        ident = failed['checkpoint_id']
        row = self.b.store.read(CACHE + ident + '/state', None)
        row.pop('checksum')
        for i, change in enumerate(({'used': -1}, {'used': True}, {'updated': 'bad'}, {'ids': []}, {'args': []}), 1):
            bad = dict(row, id=f'{i:032x}', **change)
            self.b.store.write(CACHE + bad['id'] + '/state', {**bad, 'checksum': digest(bad)})
        nested = self.b.store.root / CACHE / ('f' * 32)
        nested.mkdir()
        (nested / 'state.json').write_text('[' * 5000 + ']' * 5000, encoding='utf8')
        self.restart()
        self.assertEqual([item['id'] for item in self.b._checkpoints()], [ident])
        self.assertEqual(self.b.paper_open(self.ident)['checkpoint']['used'], 2)

    def test_invalid_stage_references_are_cache_misses(self):
        from harness import research_checkpoint as cp
        from types import SimpleNamespace
        checkpoint = SimpleNamespace(store=self.b.store, signature='fixture', path=CACHE + 'a' * 32)
        job = {'_checkpoint': checkpoint, 'cache_hits': 0}
        report = self.b._research_save({'title':'fixture','workflow':'summary'})
        for ref in ([], [report['id']], 42, [report['id'], 'stale']):
            cp.save_part(job, 'stage', 'summary', ref)
            self.assertIsNone(cp.load_stage(self.b, job, 'summary'))
            self.assertEqual(job['cache_hits'], 0)
        key = digest([checkpoint.signature, 'stage', 'summary'])
        (self.b.store.root / checkpoint.path / (key + '.json')).write_text('[' * 5000 + ']' * 5000, encoding='utf8')
        self.assertIsNone(cp.load_stage(self.b, job, 'summary'))
        self.assertEqual(job['cache_hits'], 0)

    def test_failed_checkpoint_write_does_not_charge_unsent_request(self):
        from harness import research_checkpoint as cp
        from harness.structured_output import reserve_request, StructuredOutputError
        import threading
        job = {'paper_id': self.ident, 'cancel': threading.Event()}
        cp.attach(self.b, job, ('graph', [self.ident], 'fixture', 1))
        reserve_request(job)
        with patch.object(self.b.store, 'write', side_effect=OSError('private-fixture')):
            with self.assertRaisesRegex(StructuredOutputError, '未发送请求'):
                reserve_request(job)
        self.assertEqual(job['model_requests'], 1)
        self.assertEqual(job['request_budget']['used'], 1)
        self.assertEqual(job['_checkpoint'].row['used'], 1)
        reserve_request(job)
        self.assertEqual(cp.read_manifest(self.b.store, job['checkpoint_id'])['used'], 2)

    def test_translation_resumes_with_glossary_and_budget(self):
        self.long_paper()
        def reply(prompt):
            result = self.fail_second(prompt)
            result['glossary'] = [{'source':'GraphWidget','translation':'图控件'}]
            return result
        with patch.object(self.b,'_paper_json',side_effect=reply):
            job = self.wait(self.b.research_run('translate', self.ids, language='中英对照'))
        self.assertEqual(job['status'],'failed', job)
        path = CACHE + job['checkpoint_id'] + '/state'
        row = self.b.store.read(path,None)
        row.pop('checksum'); row['status']='running'
        self.b.store.write(path,{**row,'checksum':digest(row)})
        self.restart()
        item = self.b.research_boot()['checkpoints'][0]
        self.assertEqual(item['status'],'interrupted')
        with patch.object(self.b,'_paper_json',side_effect=self.answer):
            job = self.wait(self.b.research_resume(item['id']))
        self.assertEqual(job['status'],'completed',job)
        self.assertIn('图控件',self.calls[1])
        self.assertEqual(job['cache_hits'],1)
        self.assertEqual(job['model_requests'],len(self.calls)+1)

    def test_translation_repair_resumes_only_unfinished_row(self):
        def mixed(prompt):
            self.calls.append(prompt)
            if len(self.calls)==1:
                return {'title':'failed batch','glossary':[{'source':'GraphWidget','translation':'wrong-term'}],
                        'sections':[{'paragraphs':[{'text':'badly merged paragraphs'}]}]}
            if len(self.calls)==3:
                raise TimeoutError('second row interrupted')
            return json.loads(model_answer(prompt))
        with patch.object(self.b,'_paper_json',side_effect=mixed):
            failed=self.wait(self.b.research_run('translate',self.ids,language='中英对照'))
        self.assertEqual(failed['status'],'failed',failed)
        self.assertEqual(failed['model_requests'],3)
        for path in (self.b.store.root/CACHE/failed['checkpoint_id']).glob('*.json'):
            self.assertNotIn('badly merged paragraphs',path.read_text('utf8'))
            self.assertNotIn('wrong-term',path.read_text('utf8'))
        self.restart()
        with patch.object(self.b,'_paper_json',side_effect=self.answer):
            job=self.wait(self.b.research_resume(failed['checkpoint_id']))
        self.assertEqual(job['status'],'completed',job)
        self.assertEqual(job['model_requests'],4)
        self.assertEqual(job['cache_hits'],2)
        self.assertEqual(len(self.calls),4)
        self.assertEqual(self.calls[2],self.calls[3])
        self.assertNotEqual(self.calls[1],self.calls[3])
        report=self.b._research_report(job['result']['report_id'])
        self.assertEqual([c['page'] for c in report['citations']],[1,2])
        self.assertEqual(len(report['sections'][0]['table']['rows']),2)

    def test_pipeline_export_failure_resumes_without_model_or_duplicates(self):
        with patch.object(self.b,'_paper_json',side_effect=self.answer), patch.object(self.b,'research_export',return_value={'ok':False,'msg':'fixture export failure'}):
            failed = self.wait(self.b.research_pipeline('bilingual',self.ids))
        self.assertEqual(failed['status'],'failed',failed)
        self.assertEqual(len(self.b.research_boot()['reports']),3)
        self.restart()
        with patch.object(self.b,'_paper_json',side_effect=AssertionError('replayed model')):
            job = self.wait(self.b.research_resume(failed['checkpoint_id']))
        self.assertEqual(job['status'],'completed',job)
        self.assertEqual(len(self.b.research_boot()['reports']),3)
        self.assertEqual(set(job['result']['exports']),{'pdf','docx'})

    def test_pending_delete_and_orphan_index_recovery(self):
        a,b = [self.b._research_save({'title':name,'workflow':'summary'}) for name in ('a','b')]
        with patch.object(self.b,'_remove_report_files',side_effect=PermissionError()):
            self.assertTrue(self.b.research_delete_report(a['id'],a['revision'])['ok'])
        self.b.store.write('research_reports',[{'id':'0'*32}])
        self.restart()
        self.assertEqual([r['id'] for r in self.b.research_boot()['reports']],[b['id']])
        self.assertFalse(self.b.research_report_open(a['id'])['ok'])

    def test_interrupted_pipeline_reuses_completed_stage(self):
        with patch.object(self.b, '_paper_json', side_effect=self.fail_second):
            failed = self.wait(self.b.research_pipeline('bilingual', self.ids))
        self.assertEqual(failed['status'], 'failed')
        self.restart()
        with patch.object(self.b,'_paper_json',side_effect=self.answer):
            job = self.wait(self.b.research_resume(failed['checkpoint_id']))
        self.assertEqual(job['status'],'completed',job)
        self.assertEqual(job['completed_reports'][0], failed['completed_reports'][0])
        self.assertEqual(job['request_budget']['used'], 3)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(len(self.b.research_boot()['reports']), 3)

    def test_resume_cannot_reset_exhausted_budget(self):
        self.long_paper()
        with patch('harness.research_budget.MAX_REQUESTS',1), patch.object(self.b,'_paper_json',side_effect=self.answer):
            failed = self.wait(self.b.research_run('summary', self.ids))
            self.assertEqual(failed['status'],'failed',failed)
            job = self.wait(self.b.research_resume(failed['checkpoint_id']))
        self.assertEqual(job['status'],'failed')
        self.assertIn('上限',job['error'])
        self.assertEqual(job['cache_hits'],1)
        self.assertEqual(len(self.calls),1)

    def test_graph_revision_protects_manual_edit(self):
        with patch.object(self.b, '_paper_json', side_effect=self.answer):
            self.wait(self.b.paper_generate(self.ident), True)
        self.calls.clear()
        with patch.object(self.b, '_paper_json', side_effect=self.fail_second):
            failed = self.wait(self.b.paper_generate(self.ident), True)
        paper = self.b._paper_record(self.ident)
        node = paper['graph']['nodes'][0]
        result = self.b.paper_update_item(self.ident, 'node', node['id'], {'label':'人工核对'}, paper['revision'])
        self.assertTrue(result['ok'])
        self.assertFalse(self.b.research_resume(failed['checkpoint_id'])['ok'])
        self.assertEqual(self.b._paper_record(self.ident)['graph']['nodes'][0]['label'],'人工核对')

    def test_cancelled_graph_removed_with_paper(self):
        def stop(prompt):
            self.b.paper_cancel(next(iter(self.b._paper_jobs)))
            return self.answer(prompt)
        with patch.object(self.b,'_paper_json',side_effect=stop):
            job = self.wait(self.b.paper_generate(self.ident),True)
        self.assertEqual(job['status'],'cancelled')
        paper = self.b._paper_record(self.ident)
        self.assertTrue(self.b.paper_delete(self.ident,paper['revision'])['ok'])
        self.assertFalse(self.b.research_resume(job['checkpoint_id'])['ok'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
