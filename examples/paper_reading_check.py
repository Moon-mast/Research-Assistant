"""Isolated reading contract tests. No user state, keys or model calls."""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'examples')]
os.environ['HARNESS_ENV_FILE'] = str(ROOT / 'build' / 'reader-tests' / 'no-env')
from assistant_web import Bridge
from harness.config import HarnessConfig
from harness.desktop import DesktopStore
from harness.paper_reading import checked_anchor, utf16_length
from paper_fixture import model_answer, create_pdf


class ReadingCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=ROOT / 'build')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cfg = HarnessConfig(model='fixture', base_url='http://127.0.0.1:1/v1', api_key='TEST_KEY_NOT_STORED')
        self.restart()
        path = self.root / 'fixture.pdf'
        create_pdf(path)
        self.ident = self.b.paper_import(str(path))['id']
        self.record = self.b._paper_record(self.ident)
        self.a = 'omit🚀 前文[ 1] attention'
        self.z = ' 中文 $x=1$ and ' + chr(96)+'print(1)'+chr(96)+' tail'
        self.record['blocks'] = [{'id':'p1b1','page':1,'text':self.a}, {'id':'p1b2','page':1,'text':self.z},
                                 {'id':'p2b1','page':2,'text':'This page is private.'}]
        self.b._paper_save(self.record)
        self.anchor = self.make_anchor((self.a+self.z)[4:-5])
        self.calls = []

    def restart(self):
        if hasattr(self, 'b'):
            self.b._shutdown()
        self.b = Bridge(DesktopStore(self.root / 'state'))
        self.b.config = self.cfg

    def tearDown(self):
        self.b._shutdown()

    def make_anchor(self, value):
        start = utf16_length((self.a+self.z).split(value,1)[0])
        end = start + utf16_length(value)
        return {'paper_id':self.ident,'revision':self.record['revision'],'page':1,'start':start,'end':end,
                'block_ids':(['p1b1'] if start < utf16_length(self.a) else [])+(['p1b2'] if end > utf16_length(self.a) else []),
                'text':value}

    def answer(self, prompt):
        self.calls.append(prompt)
        return json.loads(model_answer(prompt))

    def wait(self, response, research=False, status='completed'):
        self.assertTrue(response['ok'],response)
        for _ in range(500):
            job = (self.b.research_job if research else self.b.paper_job)(response['job_id'])['job']
            if job['status'] not in ('running','cancelling'):
                self.assertEqual(job['status'],status,job)
                return job
            time.sleep(.02)
        self.fail('job timed out')

    def submit(self, operation='translate', question='', parent='', anchor=None, language='中文'):
        return self.b.paper_read(self.ident,anchor or self.anchor,operation,language,question,parent,
                                 self.b._reader_connection()['token'])


class ReadingTests(ReadingCase):
    def test_multiple_questions_share_one_request_and_filter_unsupported_items(self):
        from harness.paper_reading import question_parts
        from harness.structured_output import validate_shape,StructuredOutputError
        question='用了哪个模块？准确率是多少？'
        self.assertEqual(question_parts(question),['用了哪个模块？','准确率是多少？'])
        self.assertFalse(question_parts('Do you see https://example.invalid/?a=1?'))
        self.assertFalse(question_parts('一个问题？后面是要求。'))
        def answer(prompt):
            self.calls.append(prompt)
            self.assertIn('question_2',prompt)
            return {'answer_1':'attention','answer_2':'准确率是 92.5%','insufficient':False,'quote':'attention'}
        with patch.object(self.b,'_paper_json',side_effect=answer):
            job=self.wait(self.submit('ask',question))
        self.assertEqual(job['model_requests'],1)
        self.assertIn('attention',job['result']['answer'])
        self.assertIn('证据不足',job['result']['answer'])
        self.assertNotIn('92.5',str(self.b._reading_state(self.ident)))
        with self.assertRaises(StructuredOutputError):
            validate_shape({'answer_1':'only one','insufficient':False,'quote':'attention'},'reader_parts_2')

    def test_width_changes_recover_original_but_not_exponents_or_changed_values(self):
        from harness.paper_reading import _checked_answer
        source='Accuracy reached 82.5%. The term x² is used.'
        def verify(quote):
            return _checked_answer({'answer':'准确率为 82.5%。','quote':quote,'insufficient':False},source)
        self.assertEqual(verify('Accuracy reached 82.5%．')['quote'],'Accuracy reached 82.5%.')
        for forged in ('Accuracy reached 83.5%．','The term x2 is used.','accuracy reached 82.5%.'):
            with self.assertRaisesRegex(ValueError,'引句'):
                verify(forged)

    def test_legacy_blocks_open_without_migration_or_collisions(self):
        name='papers/'+self.ident
        doc=self.b.store.read(name,None)
        for key in ('revision','blank_pages','id'):
            doc.pop(key,None)
        doc['blocks'][0].pop('id')
        doc['blocks'][1]['id']='p1b1'
        self.b.store.write(name,doc)
        origin=(self.b.store.root/(name+'.json')).read_bytes()
        opened=self.b.paper_open(self.ident)
        self.assertTrue(opened['ok'],opened)
        paper=opened['paper']
        self.assertEqual(paper['blank_pages'],[])
        self.assertEqual([r['id'] for r in paper['blocks']],['p1b2','p1b1','p2b1'])
        status=self.b.paper_open(self.ident,paper['revision'])
        self.assertTrue(status['unchanged'])
        self.assertNotIn('paper',status)
        self.assertNotIn('pdf_url',status)
        self.assertIn('paper',self.b.paper_open(self.ident,'old'))
        self.restart()
        self.assertEqual(self.b.paper_open(self.ident)['paper']['revision'],paper['revision'])
        anchor={**self.anchor,'revision':paper['revision'],'block_ids':['p1b2','p1b1']}
        with patch.object(self.b,'_paper_json',side_effect=self.answer):
            self.wait(self.submit('translate',anchor=anchor))
        self.assertEqual(origin,(self.b.store.root/(name+'.json')).read_bytes())
        doc['blocks'][0]['id']='p1b1'
        self.b.store.write(name,doc)
        self.assertIn('重复',self.b.paper_open(self.ident)['msg'])
        doc['blocks'][0]={'text':'Invalid page','page':doc['pages']+1,'id':'extra'}
        self.b.store.write(name,doc)
        self.assertIn('页码',self.b.paper_open(self.ident)['msg'])
        doc['blocks'][0]=None
        self.b.store.write(name,doc)
        self.assertIn('损坏',self.b.paper_open(self.ident)['msg'])

    def test_unreadable_cache_and_glossary_fail_closed(self):
        path=self.b.store.root/'reader-glossary.json'
        path.write_text('{"bad":',encoding='utf-8')
        self.assertIn('术语',self.b.paper_open(self.ident)['reader']['warning'])
        self.assertFalse(self.b.paper_glossary([], '')['ok'])
        self.assertFalse(self.submit()['ok'])
        self.assertEqual(path.read_text('utf-8'),'{"bad":')
        with patch.object(self.b,'_paper_json',side_effect=self.answer):
            self.wait(self.submit('explain'))
        record=self.b.store.root/'paper-reading'/(self.ident+'.json')
        record.write_text('{"broken":',encoding='utf-8')
        self.assertFalse(self.b.paper_read_history(self.ident,self.record['revision'])['ok'])
        self.assertFalse(self.submit('explain')['ok'])
        self.assertEqual(record.read_text('utf-8'),'{"broken":')
        self.assertTrue(self.b.paper_clear_reading(self.ident,self.record['revision'])['ok'])
        self.assertEqual(self.b.paper_read_history(self.ident,self.record['revision'])['turns'],[])

    def test_verified_utf16_multiblock_short_and_forged(self):
        self.assertEqual(checked_anchor(self.record,self.anchor),self.anchor)
        with patch.object(self.b,'_paper_json',side_effect=self.answer):
            for change in ({'start':True},{'start':5},{'end':500},{'revision':'invalid'},{'page':2},
                           {'block_ids':['p1b1']},{'paper_id':'wrong'},{'text':'attacker'}, {'start':-1}):
                self.assertFalse(self.submit(anchor={**self.anchor,**change})['ok'])
            self.assertFalse(self.calls)
            result = self.wait(self.submit())['result']
            self.assertIn('$x=1$', result['answer'])
            self.assertIn(chr(96)+'print(1)'+chr(96),result['answer'])
            self.assertFalse(any(t in self.calls[0] for t in ('$x=1$','print(1)','private','omit','tail',self.ident)))
            for word in ('中', '🚀', 'attention'):
                self.wait(self.submit(anchor=self.make_anchor(word)))

    def test_context_is_local_bounded_and_reopens(self):
        with patch.object(self.b,'_paper_json',side_effect=self.answer):
            turn = self.wait(self.submit('explain'))['result']
            for n in range(5):
                turn = self.wait(self.submit('ask','为什么 '+str(n),turn['id']))['result']
                self.assertEqual(turn['context_turns'],min(3,n+1))
            self.assertFalse(self.submit('ask','跨段',turn['id'],self.make_anchor('中'))['ok'])
            self.assertNotIn('private',''.join(self.calls))
        self.restart()
        self.assertEqual(len(self.b.paper_read_history(self.ident,self.record['revision'])['turns']),6)
        self.b.config=replace(self.cfg,model='other')
        self.assertFalse(self.submit('ask','跨模型',turn['id'])['ok'])
        self.assertFalse(self.b.paper_read_history(self.ident,self.record['revision'])['turns'])
        self.assertNotIn(self.cfg.api_key, ''.join(f.read_text('utf-8') for f in self.b.store.root.rglob('*.json')))

    def test_missing_key_malformed_evidence_insufficient_and_limits(self):
        self.b.config=replace(self.cfg,api_key='',base_url='https://example.invalid/v1')
        self.assertIn('密钥',self.submit()['msg'])
        self.b.config=replace(self.cfg,context_budget_tokens=3000)
        self.assertIn('预算',self.submit('ask','中'*999)['msg'])
        self.assertFalse(self.submit('ask','')['ok'])
        with patch.object(self.b,'_paper_json',return_value={'answer':'不应显示','quote':'This page is private.','insufficient':False}):
            self.wait(self.submit('explain'),status='failed')
        with patch.object(self.b,'_paper_json',return_value={'answer':'不应显示','quote':'','insufficient':True}):
            self.assertIn('证据不足',self.wait(self.submit('explain'))['result']['answer'])
        with patch.object(self.b,'_paper_json',return_value={'translations':[{'text':'漏了标记','translation_id':'T1'}]}):
            self.wait(self.submit(),status='failed')

    def test_cancel_concurrency_restart_and_privacy(self):
        gate = threading.Event()
        ready = threading.Event()
        def slow(prompt):
            ready.set()
            gate.wait(4)
            return self.answer(prompt)
        with patch.object(self.b,'_paper_json',side_effect=slow):
            start = self.submit('explain')
            self.assertTrue(ready.wait(3))
            self.assertFalse(self.submit()['ok'])
            self.assertFalse(self.b.paper_delete(self.ident,self.record['revision'])['ok'])
            self.assertFalse(self.b.paper_clear_reading(self.ident,self.record['revision'])['ok'])
            self.assertTrue(self.b.paper_cancel(start['job_id'])['ok'])
            gate.set()
            self.wait(start,status='cancelled')
        self.restart()
        item = self.b.paper_open(self.ident)
        self.assertIsNone(item['checkpoint'])
        self.assertFalse(self.b.research_boot()['checkpoints'])
        cp = item['reader']['checkpoints'][0]
        self.assertEqual(cp['used'],1)
        self.assertEqual(len(self.calls),1)
        self.b.config=replace(self.cfg,model='other')
        self.assertFalse(self.b.paper_open(self.ident)['reader']['checkpoints'])
        self.assertFalse(self.b.research_resume(cp['id'])['ok'])
        self.b.config=self.cfg
        with patch.object(self.b,'_paper_json',side_effect=self.answer):
            job=self.wait(self.b.research_resume(cp['id']))
            self.assertEqual(job['model_requests'],2)
        self.assertTrue(self.b.paper_clear_reading(self.ident,self.record['revision'])['ok'])
        self.assertFalse(self.b.paper_read_history(self.ident,self.record['revision'])['turns'])
        self.assertTrue(self.b.paper_delete(self.ident,self.record['revision'])['ok'])
        self.assertFalse((self.b.store.root/'paper-reading'/(self.ident+'.json')).exists())

    def test_term_change_hides_old_translation_resume_without_overwriting_it(self):
        with patch.object(self.b,'_paper_json',side_effect=TimeoutError('test')):
            self.wait(self.submit(),status='failed')
        cp=self.b.paper_open(self.ident)['reader']['checkpoints'][0]
        terms=self.b.paper_glossary()
        saved=self.b.paper_glossary([{'en':'attention','zh':'注意力'}],terms['revision'])
        self.assertTrue(saved['ok'])
        self.assertFalse(self.b.paper_open(self.ident)['reader']['checkpoints'])
        self.assertFalse(self.b.research_resume(cp['id'])['ok'])
        self.assertTrue(self.b.paper_glossary([],saved['revision'])['ok'])
        self.assertEqual(self.b.paper_open(self.ident)['reader']['checkpoints'][0]['id'],cp['id'])

    def test_revision_conflict_does_not_write(self):
        def conflict(prompt):
            self.record['revision']='new'
            self.b._paper_save(self.record)
            return self.answer(prompt)
        with patch.object(self.b,'_paper_json',side_effect=conflict):
            self.wait(self.submit('explain'),status='failed')
        self.assertFalse(self.b._reading_state(self.ident)['turns'])


if __name__ == '__main__':
    unittest.main()
