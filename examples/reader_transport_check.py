"""Exercise the selection bridge through the actual SDK and a loopback HTTP fixture."""
from dataclasses import replace
import json
import threading
import time
import unittest
from unittest.mock import patch

from paper_reading_check import ReadingCase
from structured_output_check import endpoint
from model_reliability_check import streaming
from harness.client import build_client


class ReaderWireTests(ReadingCase):
    def test_local_schema_and_compatibility_use_the_same_budget(self):
        good=json.dumps({'answer':'选段讨论注意力','quote':'attention','insufficient':False})
        unsupported=(400,{'message':'response_format is unsupported','param':'response_format'})
        with endpoint([unsupported,unsupported,good,good]) as (_,calls,cfg):
            self.b.config=replace(cfg,model='paper-assistant-1.5b',llm_retry_max=2)
            job=self.wait(self.submit('explain'))
            self.assertEqual(job['structured_fallbacks'],2)
            self.assertEqual(job['model_requests'],3)
            self.assertEqual(calls[0]['response_format']['type'],'json_schema')
            self.assertEqual(calls[1]['response_format'],{'type':'json_object'})
            self.assertNotIn('response_format',calls[2])
            self.wait(self.submit('ask','How?'))
            self.assertNotIn('response_format',calls[3])
        with endpoint([unsupported]) as (_,calls,cfg):
            self.b.config=replace(cfg,model='paper-assistant-1.5b',llm_retry_max=0)
            self.wait(self.submit('explain'),status='failed')
            self.assertEqual(len(calls),1)

    def test_missing_field_and_rate_limit_share_three_charges(self):
        good=json.dumps({'answer':'选段讨论注意力','quote':'attention','insufficient':False})
        with endpoint([(429,{'message':'test-private-message'}),'{"answer":"wrong"}',good]) as (_,calls,cfg):
            self.b.config=replace(cfg,llm_retry_max=2,llm_retry_backoff_initial_ms=1)
            job=self.wait(self.submit('explain'))
            self.assertEqual(job['model_requests'],3)
            self.assertEqual(job['format_recoveries'],1)
            self.assertEqual(len(calls),3)
            for request in calls:
                content=request['messages'][-1]['content']
                self.assertIn('attention',content)
                self.assertNotIn('private',content)
                self.assertNotIn('omit',content)
                self.assertNotIn('tail',content)
                self.assertNotIn('wrong',content)
                self.assertNotIn('tools',request)
        self.assertNotIn('test-private-message',str(job))

    def test_retained_budget_after_dropped_headers_and_auth(self):
        with endpoint(['DROP']) as (_,calls,cfg):
            self.b.config=replace(cfg,llm_retry_max=0)
            job=self.wait(self.submit('explain'),status='failed')
            self.assertEqual(len(calls),1)
            self.assertEqual(job['model_requests'],1)
            self.assertNotIn(cfg.api_key,job['error'])
        with endpoint([(401,{'message':'PRIVATE_INPUT'})]) as (_,calls,cfg):
            self.b.config=cfg
            job=self.wait(self.submit('explain'),status='failed')
            self.assertIn('认证失败',job['error'])
            self.assertNotIn('PRIVATE_INPUT',job['error'])
            self.assertEqual(len(calls),1)
        self.assertFalse(self.b._reading_state(self.ident)['turns'])

    def test_total_deadline_rejects_late_answer(self):
        gate=threading.Event()
        def hold(handler,index):
            gate.wait(3)
        with streaming(hold) as (cfg,calls):
            self.b.config=replace(cfg,request_timeout=.45,llm_retry_max=0)
            try:
                start=time.monotonic()
                job=self.wait(self.submit('ask','Question'),status='failed')
                self.assertLess(time.monotonic()-start,2)
                self.assertRegex(job['error'],'超时|时限')
                self.assertEqual(len(calls),1)
            finally:
                gate.set()
        self.assertFalse(self.b._reading_state(self.ident)['turns'])

    def test_partial_sse_never_commits_and_never_exposes_fragment(self):
        def partial(handler,index):
            handler.start_stream()
            handler.chunk({'content':'{"answer":"private partial'})
        with streaming(partial) as (cfg,calls):
            # Select the provider's SSE behavior while forcing the actual SDK to use loopback.
            self.b.config=replace(cfg,base_url='https://api.deepseek.com/v1',llm_retry_max=0)
            with patch.object(self.b,'_media_client',side_effect=lambda:build_client(cfg)):
                job=self.wait(self.submit('ask','why'),status='failed')
            self.assertTrue(calls[0]['stream'])
            self.assertEqual(len(calls),1)
            self.assertIn('流式',job['error'])
            self.assertNotIn('private partial',str(job))
            self.assertFalse(self.b._reading_state(self.ident)['turns'])


if __name__=='__main__':
    unittest.main()
