"""Real SDK / local HTTP regressions for bounded, evidence-preserving JSON recovery."""
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from contextlib import contextmanager
from dataclasses import replace
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(Path(__file__).parent))
from harness.config import HarnessConfig
from harness.client import build_client
from harness.paper_workspace import PaperWorkspaceMixin
from harness.research_budget import ResearchBudgetMixin,MAX_REQUESTS
from harness.structured_output import strict_json,StructuredOutputError
from harness.research_core import validate_report

QUOTE='The experiment uses Dataset A.'
GOOD={'title':'证据报告','sections':[{'heading':'结果','paragraphs':[{'text':'实验条件','evidence':[{'paper_id':'p','block_id':'b','quote':QUOTE}]}]}]}

@contextmanager
def endpoint(responses,stream=False):
    calls=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            request=json.loads(self.rfile.read(int(self.headers['Content-Length'])));calls.append(request)
            value=responses(request,len(calls)) if callable(responses) else responses[min(len(calls)-1,len(responses)-1)]
            if value=='DROP':self.close_connection=True;return
            if value=='EMPTY_STREAM':
                self.send_response(200);self.send_header('Content-Type','text/event-stream');self.end_headers();self.close_connection=True;return
            if isinstance(value,tuple):
                status,body=value;raw=json.dumps({'error':body}).encode();self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw);return
            content,finish=value if isinstance(value,list) else (value,'stop')
            if request.get('stream'):
                self.send_response(200);self.send_header('Content-Type','text/event-stream');self.send_header('Connection','close');self.end_headers();self.close_connection=True
                for delta,end in [({'content':content},None),({},finish)]:
                    chunk={'id':'fixture','object':'chat.completion.chunk','created':0,'model':'fixture','choices':[{'index':0,'delta':delta,'finish_reason':end}]}
                    self.wfile.write(('data: '+json.dumps(chunk)+'\n\n').encode())
                self.wfile.write(b'data: [DONE]\n\n');return
            raw=json.dumps({'id':'fixture','object':'chat.completion','created':0,'model':'fixture','choices':[{'index':0,'message':{'role':'assistant','content':content},'finish_reason':finish}]}).encode()
            self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=server.serve_forever,daemon=True).start()
    cfg=HarnessConfig(base_url=f'http://127.0.0.1:{server.server_port}/v1',model='fixture',api_key='fixture-key',llm_max_tokens=32)
    target=SimpleNamespace(config=replace(cfg,base_url='https://api.deepseek.com/v1') if stream else cfg,
        _media_client=lambda:build_client(cfg),_research_prompt_limit=lambda:9000)
    target._paper_json=lambda prompt:PaperWorkspaceMixin._paper_json(target,prompt)
    try:yield target,calls,cfg
    finally:server.shutdown();server.server_close()

def job():return {'cancel':threading.Event(),'progress':'阅读与总结，分块 2/4'}
def run(target,state):return ResearchBudgetMixin._research_call(target,'请返回 JSON 报告。资料内容固定。',state)

class StructuredCheck(unittest.TestCase):
    def test_upstream_stream_error_switches_to_buffered_stream(self):
        error=(502,{'message':'Upstream response stream ended before completion'})
        with endpoint([error,error,json.dumps(GOOD)]) as (target,calls,_):
            self.assertEqual(run(target,job()),GOOD)
        self.assertEqual(len(calls),3);self.assertTrue(calls[-1]['stream'])

    def test_empty_unfinished_stream_can_recover_without_accepting_it(self):
        with endpoint(['EMPTY_STREAM',json.dumps(GOOD)],True) as (target,calls,_):
            self.assertEqual(run(target,job()),GOOD)
        self.assertEqual(len(calls),2)

    def test_gateway_disconnect_recovers_with_buffered_stream(self):
        def replies(request,index):return json.dumps(GOOD) if request.get('stream') else 'DROP'
        with endpoint(replies) as (target,calls,_):
            state=job();self.assertEqual(run(target,state),GOOD)
        self.assertEqual(len(calls),3);self.assertEqual(state['model_requests'],3)
        self.assertFalse(calls[0].get('stream'));self.assertTrue(calls[2]['stream'])
        self.assertEqual(calls[0]['messages'],calls[2]['messages'])
        self.assertEqual(state['transport_recoveries'],1)

    def test_gateway_disconnect_stops_after_three_requests(self):
        from harness.client import ModelConnectionError
        with endpoint(['DROP']) as (target,calls,_):
            state=job()
            with self.assertRaises(ModelConnectionError):run(target,state)
        self.assertEqual(len(calls),3);self.assertEqual(state['model_requests'],3)

    def test_exact_6741_column_error_recovers_only_current_request(self):
        broken='{"title":"test",'+(' '*6725)+"'bad':1}"
        with endpoint([broken,json.dumps(GOOD)]) as (target,calls,cfg):
            state=job();self.assertEqual(run(target,state),GOOD)
        self.assertEqual(len(calls),2);self.assertEqual(state['model_requests'],2)
        self.assertEqual(calls[0]['response_format'],{'type':'json_object'})
        self.assertEqual(calls[0]['messages'][1],calls[1]['messages'][1])
        self.assertIn('JSON 格式错误',calls[1]['messages'][0]['content'])
        self.assertNotIn(broken,calls[1]['messages'][0]['content'])

    def test_repeated_invalid_json_fails_with_location_without_raw_content(self):
        with endpoint(['{"title":1,private-marker}']) as (target,calls,_):
            with self.assertRaises(StructuredOutputError) as captured:run(target,job())
        self.assertEqual(len(calls),2);self.assertIn('分块 2/4',str(captured.exception));self.assertIn('第 1 行',str(captured.exception));self.assertNotIn('private-marker',str(captured.exception))

    def test_explicit_unsupported_mode_downgrades_and_is_charged(self):
        unsupported=(400,{'message':'response_format is unsupported','param':'response_format'})
        with endpoint([unsupported,'{"bad":1,}',json.dumps(GOOD)]) as (target,calls,_):
            state=job();self.assertEqual(run(target,state),GOOD);self.assertEqual(state['model_requests'],3)
            self.assertEqual(state['structured_fallbacks'],1);run(target,state)
        self.assertEqual(len(calls),4);self.assertNotIn('response_format',calls[1]);self.assertNotIn('response_format',calls[3])

    def test_other_400_and_401_never_trigger_mode_downgrade(self):
        for status in (400,401):
            with endpoint([(status,{'message':'invalid model','param':'model'})]) as (target,calls,_):
                with self.assertRaises(Exception):run(target,job())
            self.assertEqual(len(calls),1)

    def test_truncation_is_not_accepted_and_only_shortens_output(self):
        for streamed in (False,True):
            with endpoint([[json.dumps(GOOD),'length'],json.dumps(GOOD)],streamed) as (target,calls,_):
                state=job();self.assertEqual(run(target,state),GOOD)
            self.assertEqual(len(calls),2);self.assertEqual(state['model_requests'],2)
            self.assertIn('截断',calls[1]['messages'][0]['content'])
            self.assertEqual(calls[0].get('max_tokens',calls[0].get('max_completion_tokens')),calls[1].get('max_tokens',calls[1].get('max_completion_tokens')))

    def test_shape_recovery_and_original_evidence_checks(self):
        forged=json.loads(json.dumps(GOOD));forged['sections'][0]['paragraphs'][0]['evidence'][0]['quote']='Completely fabricated evidence.'
        with endpoint(['{"title":"bad","sections":"wrong"}',json.dumps(forged)]) as (target,calls,_):
            value=run(target,job())
        self.assertEqual(len(calls),2)
        with self.assertRaisesRegex(ValueError,'没有生成可核对证据'):
            validate_report(value,[{'paper_id':'p','id':'b','paper_title':'source','page':1,'text':QUOTE}])

    def test_recovery_respects_budget_and_cancellation(self):
        state=job();state['model_requests']=MAX_REQUESTS-1
        with endpoint(['{bad}']) as (target,calls,_):
            with self.assertRaisesRegex(StructuredOutputError,'调用上限'):run(target,state)
        self.assertEqual(len(calls),1);self.assertEqual(state['model_requests'],MAX_REQUESTS)
        state=job()
        def cancel(request,index):state['cancel'].set();return '{bad}'
        with endpoint(cancel) as (target,calls,_):
            with self.assertRaisesRegex(StructuredOutputError,'取消'):run(target,state)
        self.assertEqual(len(calls),1)

    def test_transport_retry_and_recovery_share_three_attempt_cap(self):
        with endpoint([(503,{'message':'server unavailable'}),'{bad}',json.dumps(GOOD)]) as (target,calls,_):
            state=job();self.assertEqual(run(target,state),GOOD)
        self.assertEqual(len(calls),3);self.assertEqual(state['model_requests'],3)

    def test_transport_and_repair_cannot_send_a_fourth_request(self):
        with endpoint([(503,{'message':'unavailable'}),'{bad}',(503,{'message':'unavailable'}),json.dumps(GOOD)]) as (target,calls,_):
            state=job()
            with self.assertRaisesRegex(StructuredOutputError,'3 次请求'):run(target,state)
        self.assertEqual(len(calls),3);self.assertEqual(state['model_requests'],3)

    def test_separate_stages_share_the_same_exhaustion_boundary(self):
        budget={'used':MAX_REQUESTS-1};first=job();second=job()
        first['request_budget']=second['request_budget']=budget
        with endpoint([json.dumps(GOOD)]) as (target,calls,_):
            self.assertEqual(run(target,first),GOOD)
            with self.assertRaisesRegex(StructuredOutputError,'工作流已达到'):run(target,second)
        self.assertEqual(len(calls),1);self.assertEqual(budget['used'],MAX_REQUESTS)

    def test_strict_json_does_not_rewrite_quotes_or_accept_duplicate_keys(self):
        original={'quote':"author's experiment",'formula':'f("x") = x'}
        self.assertEqual(strict_json(json.dumps(original)),original)
        for raw in ('{"a":1,}','{"a":1,"a":2}','{"a":NaN}',"{'a':1}"):
            with self.assertRaises(ValueError):strict_json(raw)

    def test_non_finite_and_unencodable_json_trigger_bounded_repair(self):
        for raw in ('{"title":"ok","sections":[],"extra":1e999}',
                    r'{"title":"\ud800","sections":[]}', r'{"title":"ok","sections":[],"\udfff":0}'):
            with self.subTest(raw=raw), endpoint([raw,json.dumps(GOOD)]) as (target,calls,_):
                state=job()
                self.assertEqual(run(target,state),GOOD)
                self.assertEqual(len(calls),2)
                self.assertEqual(state['format_recoveries'],1)
        self.assertEqual(strict_json(r'{"text":"\ud83d\ude00","n":1.25}'),{'text':'\U0001f600','n':1.25})

    def test_unrelated_errors_cannot_poison_response_format_cache(self):
        for body in ({'message':'Unknown model for requested response_format','param':'model'},
                     {'message':'Unknown field in response_format schema','param':'response_format.json_schema.schema'},
                     {'message':'response_format_hint is unsupported','param':'response_format_hint'}):
            with self.subTest(body=body), endpoint([(400,body),json.dumps(GOOD)]) as (target,calls,_):
                with self.assertRaisesRegex(StructuredOutputError,'400'):
                    run(target,job())
                self.assertEqual(len(calls),1)
                self.assertEqual(run(target,job()),GOOD)
                self.assertEqual(calls[1]['response_format'],{'type':'json_object'})

    def test_pipeline_preserves_completed_stage_and_reports_failed_step(self):
        from assistant_web import Bridge
        from harness.desktop import DesktopStore
        from paper_fixture import create_pdf,model_answer
        def replies(request,index):
            prompt=request['messages'][1]['content']
            return '{bad}' if '分块梳理论文的问题' in prompt else model_answer(prompt)
        with tempfile.TemporaryDirectory(dir=ROOT/'build') as directory,endpoint(replies) as (_,calls,cfg):
            root=Path(directory);create_pdf(root/'test.pdf');bridge=Bridge(DesktopStore(root/'data'));bridge.config=cfg
            try:
                ident=bridge.paper_import(str(root/'test.pdf'))['id'];started=bridge.research_pipeline('reading',[ident]);self.assertTrue(started['ok'],started)
                end=time.monotonic()+20
                while time.monotonic()<end:
                    state=bridge.research_job(started['job_id'])['job']
                    if state['status'] not in ('running','cancelling'):break
                    time.sleep(.02)
                self.assertEqual(state['status'],'failed',state);self.assertIn('步骤 2/4',state['error']);self.assertIn('分块 1/1',state['error'])
                self.assertEqual(len(state['completed_reports']),1);self.assertTrue(bridge._research_report(state['completed_reports'][0]))
                self.assertEqual(state['request_budget']['used'],len(calls));self.assertEqual(len(calls),3)
            finally:bridge._shutdown()

if __name__=='__main__':unittest.main(verbosity=2)
