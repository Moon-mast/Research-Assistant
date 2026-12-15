"""Use the real local index and host-side citation mapper. Model responses are bounded fixtures."""
from dataclasses import replace
import json
import threading
import unittest
from unittest.mock import patch

from paper_reading_check import ReadingCase
from harness.structured_output import validate_shape, StructuredOutputError


class QuestionTests(ReadingCase):
    def setUp(self):
        super().setUp()
        self.cfg=replace(self.cfg,context_budget_tokens=7100)
        self.b.config=self.cfg
        self.record['blocks']=[{'id':f'p{1+i//3}b{1+i%3}','page':1+i//3,
            'text':f'Latency benchmark {i} measured on Dataset A was {10+i} ms. '+'Comparisons in context. '*32}
            for i in range(6)]
        self.b._paper_save(self.record)
        self.inputs=['qa',[self.ident],'latency benchmark',1,2,'中文']

    def start(self):
        return self.b.research_run(*self.inputs)

    def test_synthesis_credits_only_provided_quotes_and_states_cost(self):
        plan=self.b.research_preview(*self.inputs[:-1])
        self.assertGreaterEqual(plan['requests_upper'],3,plan)
        self.assertNotIn('model_requests',plan)
        with patch.object(self.b,'_paper_json',side_effect=self.answer):
            job=self.wait(self.start(),research=True)
        report=self.b._research_report(job['result']['report_id'])
        self.assertEqual(job['model_requests'],plan['requests_upper'])
        self.assertTrue(all(len(prompt.encode())<=4500 and self.ident not in prompt for prompt in self.calls))
        self.assertTrue(all('学术证据问答' in prompt for prompt in self.calls))
        self.assertIn('综合各组',self.calls[-1])
        self.assertEqual(report['sections'][0]['heading'],'综合答复')
        self.assertTrue(all(c['paper_id']==self.ident for c in report['citations']))
        self.assertEqual(len({(r['block_id'],r['quote']) for r in report['citations']}),len(report['citations']))
        self.assertEqual(len(report['sections']),len(self.calls))
        self.assertTrue(all(len(r['text'])<=200 for r in json.loads(self.calls[-1].split('资料：')[1])['sources']))

    def test_compact_loopback_citations_bind_to_visible_passages_only(self):
        self.b.config=replace(self.cfg,model='paper-assistant-1.5b')
        plan=self.b.research_preview(*self.inputs[:-1])
        self.assertIn('片段编号',plan['coverage'])
        with patch.object(self.b,'_paper_json',side_effect=self.answer):
            job=self.wait(self.start(),research=True)
        report=self.b._research_report(job['result']['report_id'])
        first=json.loads(self.calls[0].split('资料：',1)[1])['原文']['B1']
        self.assertLessEqual(len(first),300)
        self.assertNotIn(self.ident,''.join(self.calls))
        self.assertIn(' '.join(first.split()),[c['quote'] for c in report['citations']])
        forged={'insufficient':False,'answer':'made up','refs':['B999']}
        with patch.object(self.b,'_paper_json',return_value=forged):
            rejected=self.wait(self.start(),research=True,status='failed')
        self.assertIn('不存在',rejected['error'])

    def test_no_evidence_never_retains_invented_answers_or_spends_on_synthesis(self):
        def abstain(prompt):
            self.calls.append(prompt)
            return {'answer':'Unsupported result','insufficient':True,'evidence':[]}
        with patch.object(self.b,'_paper_json',side_effect=abstain):
            job=self.wait(self.start(),research=True)
        report=self.b._research_report(job['result']['report_id'])
        self.assertIn('证据不足',report['scope'][0])
        self.assertFalse(report['sections'] or report['citations'])
        self.assertNotIn('Unsupported result',str(report))
        self.assertFalse(any('综合各组' in p for p in self.calls))

    def test_failure_in_synthesis_resumes_only_that_request(self):
        def fail(prompt):
            if '综合各组' in prompt:
                raise TimeoutError('synthesis interrupted')
            return self.answer(prompt)
        with patch.object(self.b,'_paper_json',side_effect=fail):
            failed=self.wait(self.start(),research=True,status='failed')
        self.assertFalse(self.b.research_boot()['reports'])
        self.restart()
        self.calls=[]
        with patch.object(self.b,'_paper_json',side_effect=self.answer):
            resumed=self.wait(self.b.research_resume(failed['checkpoint_id']),research=True)
        self.assertEqual(len(self.calls),1)
        self.assertIn('综合各组',self.calls[0])
        self.assertEqual(resumed['model_requests'],failed['model_requests']+1)

    def test_unseen_or_duplicate_evidence_fails(self):
        def respond(prompt):
            result=self.answer(prompt)
            result['evidence'][1]=result['evidence'][0].copy()
            return result
        with patch.object(self.b,'_paper_json',side_effect=respond):
            failed=self.wait(self.start(),research=True,status='failed')
        self.assertIn('重复',failed['error'])
        with self.assertRaises(StructuredOutputError):
            validate_shape({'insufficient':'false','answer':'x','evidence':[]},'qa_answer')
        self.assertFalse(self.b.research_boot()['reports'])

    def test_duplicate_jobs_and_late_source_replacement(self):
        ready,release=threading.Event(),threading.Event()
        def blocked(prompt):
            ready.set()
            release.wait(5)
            return self.answer(prompt)
        with patch.object(self.b,'_paper_json',side_effect=blocked):
            started=self.start()
            self.assertTrue(ready.wait(3))
            try:
                self.assertIn('未重复',self.start()['msg'])
                changed=self.b._paper_record(self.ident)
                changed['blocks'][0]['text']='A replacement made while the job was active.'
                self.b._paper_save(changed)
            finally:
                release.set()
            failed=self.wait(started,research=True,status='failed')
        self.assertIn('过期',failed['error'])
        self.assertFalse(self.b.research_boot()['reports'])

    def test_ocr_excludes_reading_and_research_only_for_the_affected_paper(self):
        gate=threading.Event()
        started=self.b._research_start('ocr',lambda job:gate.wait(5),[self.ident])
        try:
            self.assertIn('OCR',self.start()['msg'])
            self.assertIn('OCR',self.b.research_lookup(*self.inputs[:-1])['msg'])
            self.assertIn('OCR',self.b.paper_layout(self.ident,self.record['revision'],1)['msg'])
        finally:
            gate.set()
        self.wait(started,research=True)
        self.assertTrue(self.b.research_preview(*self.inputs[:-1])['ok'])


if __name__=='__main__':
    unittest.main()
