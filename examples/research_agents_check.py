"""Autonomous routing, evidence validation and restart without a live provider."""
import json
import threading
from unittest.mock import patch
import unittest

from paper_reading_check import ReadingCase
from harness.structured_output import validate_shape, StructuredOutputError


class TeamTests(ReadingCase):
    def setUp(self):
        super().setUp()
        self.record['blocks']=[
            {'id':'p1b1','page':1,'text':'GraphWidget method improves document comprehension.'},
            {'id':'p2b1','page':2,'text':'Dataset A is the benchmark for evaluation with accuracy 82.5%.'}]
        self.b._paper_save(self.record)
        self.question='How is GraphWidget evaluated on Dataset A?'

    def start(self,last=0):
        return self.b.research_run('team',[self.ident],self.question,1,last)

    def result(self,job):
        return self.b._research_report(job['result']['report_id'])

    def test_feedback_search_and_model_accounting(self):
        with patch.object(self.b,'_paper_json',side_effect=self.answer):
            preview=self.b.research_preview('team',[self.ident],self.question)
            self.assertEqual(preview['requests_upper'],7)
            self.assertEqual(len(self.calls),0)
            job=self.wait(self.start(),research=True)
        self.assertEqual(job['model_requests'],5)
        report=self.result(job)
        self.assertEqual(report['team']['status'],'accepted')
        self.assertEqual(report['citations'][0]['page'],2)
        self.assertEqual([e['action'] for e in report['team']['trace']],['plan','search','draft','search','search','draft','accept'])
        self.assertNotIn(self.ident,''.join(self.calls))
        self.assertFalse(self.b.research_boot()['checkpoints'])

    def test_numeric_guard_overrides_accept_and_caps_unresolved_draft(self):
        def unsupported(prompt):
            data=self.answer(prompt)
            if prompt.startswith('科研协作撰写'):
                data['claims'][0]['text']='Accuracy is 99.2%.'
            if prompt.startswith('科研协作审查'):
                data['action']='accept'
            return data
        with patch.object(self.b,'_paper_json',side_effect=unsupported):
            job=self.wait(self.start(last=1),research=True)
        report=self.result(job)
        self.assertEqual(job['model_requests'],7)
        self.assertEqual(report['team']['status'],'insufficient')
        self.assertFalse(report['sections'])
        self.assertNotIn('99.2',str(report))
        self.assertTrue(any(t['action']=='revise' for t in report['team']['trace']))
        self.assertNotIn('accuracy 82.5%',''.join(self.calls))

    def test_invalid_source_cannot_be_accepted_or_cached(self):
        def forged(prompt):
            payload=self.answer(prompt)
            if prompt.startswith('科研协作撰写'):
                payload['claims'][0]['evidence'][0]['quote']='A fabricated conclusion.'
            return payload
        with patch.object(self.b,'_paper_json',side_effect=forged):
            job=self.wait(self.start(),research=True,status='failed')
        self.assertIn('引句',job['error'])
        self.assertFalse(self.b.research_boot()['reports'])
        for file in (self.b.store.root/'research-checkpoints').rglob('*.json'):
            saved=file.read_text('utf-8')
            self.assertNotIn('fabricated',saved)
            self.assertNotIn(self.cfg.api_key,saved)

    def test_compact_quotes_must_resolve_uniquely_inside_the_actual_prompt(self):
        from harness.research_agents import _validate_draft
        row=self.record['blocks'][0]
        hit={'paper_id':self.ident,'block_id':row['id']}
        packet=({'ref':'E1','text':row['text']},hit)
        def payload(evidence):
            return validate_shape({'action':'draft','claims':[{'text':'本文提出 GraphWidget。','evidence':evidence}]},'team_write')
        for form in ('GraphWidget method', ['GraphWidget method']):
            checked=_validate_draft(payload(form),[packet],[self.record])
            self.assertEqual(checked['citations'][0]['block_id'],row['id'])
        with self.assertRaisesRegex(ValueError,'唯一'):
            _validate_draft(payload('GraphWidget method'),[packet,({'ref':'E2','text':row['text']},hit)],[self.record])
        with self.assertRaisesRegex(ValueError,'唯一'):
            _validate_draft(payload('Dataset A is the benchmark'),[packet],[self.record])
        with self.assertRaisesRegex(ValueError,'未提供'):
            _validate_draft(payload([{'ref':'E999','quote':'GraphWidget method'}]),[packet],[self.record])

    def test_interrupt_and_resume_only_unchecked_node(self):
        def fail_reviewer(prompt):
            if prompt.startswith('科研协作审查'):
                raise ValueError('interrupted')
            return self.answer(prompt)
        with patch.object(self.b,'_paper_json',side_effect=fail_reviewer):
            self.wait(self.start(),research=True,status='failed')
        self.restart()
        cp=self.b.research_boot()['checkpoints'][0]
        self.assertEqual(cp['used'],3)
        self.assertEqual(cp['done'],2)
        with patch.object(self.b,'_paper_json',side_effect=self.answer):
            resumed=self.wait(self.b.research_resume(cp['id']),research=True)
        self.assertEqual(resumed['model_requests'],6)
        self.assertGreaterEqual(resumed['cache_hits'],3)
        self.assertEqual(sum(p.startswith('科研协作规划') for p in self.calls),1)
        self.assertEqual(self.result(resumed)['team']['status'],'accepted')

    def test_draft_can_autonomously_request_search_and_stop(self):
        def request_more(prompt):
            if prompt.startswith('科研协作撰写'):
                return {'action':'search','query':'Dataset A','claims':[]}
            return self.answer(prompt)
        with patch.object(self.b,'_paper_json',side_effect=request_more):
            job=self.wait(self.start(),research=True)
        self.assertEqual(job['model_requests'],3)
        self.assertEqual(self.result(job)['team']['status'],'insufficient')
        self.assertTrue(any(t['role']=='证据分析员' and t['action']=='search' for t in job['agent_trace']))

    def test_cancel_and_shape(self):
        ready,gate=threading.Event(),threading.Event()
        def slow(prompt):
            ready.set()
            gate.wait(3)
            return self.answer(prompt)
        with patch.object(self.b,'_paper_json',side_effect=slow):
            start=self.start()
            self.assertTrue(ready.wait(3))
            self.assertFalse(self.b.paper_delete(self.ident,self.record['revision'])['ok'])
            self.b.research_cancel(start['job_id'])
            gate.set()
            self.wait(start,research=True,status='cancelled')
        self.assertFalse(self.b.research_boot()['reports'])
        self.assertEqual(len(self.calls),1)
        for kind,data in [('team_plan',{'queries':[3]}),('team_review',{'action':'run_tool'}),
                          ('team_write',{'action':'draft','claims':[{'text':'x','evidence':[{}]}]})]:
            with self.assertRaises(StructuredOutputError):
                validate_shape(data,kind)


if __name__=='__main__':
    unittest.main()
