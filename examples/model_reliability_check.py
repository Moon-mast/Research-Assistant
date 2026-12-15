"""Offline tests for the shared research/graph request boundary."""
from contextlib import contextmanager
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from structured_output_check import endpoint, job, run, GOOD
from harness.client import build_client, research_completion
from harness.config import HarnessConfig
from harness.structured_output import StructuredOutputError


@contextmanager
def streaming(handler):
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args): pass

        def do_POST(self):
            calls.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
            try:
                handler(self, len(calls))
            except OSError:  # expected disconnect on timeout/cancellation
                pass

        def start_stream(self):
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.end_headers()

        def chunk(self, delta, finish=None):
            data = {'id':'x','model':'test','created':0,'object':'chat.completion.chunk',
                    'choices':[{'index':0,'delta':delta,'finish_reason':finish}]}
            self.wfile.write(('data: '+json.dumps(data)+'\n\n').encode())

    with ThreadingHTTPServer(('127.0.0.1',0),Handler) as server:
        threading.Thread(target=server.serve_forever,args=(.02,),daemon=True).start()
        try:
            yield HarnessConfig(base_url=f'http://127.0.0.1:{server.server_port}/v1',api_key='fixture',
                                llm_retry_backoff_initial_ms=1), calls
        finally:
            server.shutdown()


def ask(cfg, state, pieces):
    with build_client(cfg) as client:
        return research_completion(client, cfg, state, messages=[{'role':'user','content':'fixture'}], on_delta=pieces.append)


class ReliabilityCheck(unittest.TestCase):
    def test_transient_and_empty_share_charges_and_recover(self):
        for first in (429,503):
            with endpoint([(first,{'message':'private-body'}),'  ',json.dumps(GOOD)]) as (target,calls,cfg):
                cfg.llm_retry_backoff_initial_ms = 1
                state, charges = job(), []
                state.update(request_budget={'used':50}, _checkpoint_charge=charges.append)
                self.assertEqual(run(target,state),GOOD)
                self.assertEqual(charges,[51,52,53])
                self.assertEqual(len(calls),3)

    def test_disable_all_retries_and_redact(self):
        for reply,expected in [((429,{'message':'private-body'}),'429'), ((503,{'message':'private-body'}),'503'),
                               ((400,{'message':'response_format unsupported private-body'}),'400'),
                               ('', '空响应'), ('private-body','JSON'), (['private-body','content_filter'],'拒答')]:
            with endpoint([reply]) as (target,calls,cfg):
                cfg.llm_retry_max=0
                with self.assertRaisesRegex(StructuredOutputError,expected) as exc:
                    run(target,job())
                self.assertEqual(len(calls),1)
                text=str(exc.exception)
                self.assertIn('分块 2/4',text)
                self.assertIn('1 次请求',text)
                self.assertNotIn('private-body',text)

    def test_cancel_while_waiting_for_headers(self):
        state=job()
        release=threading.Event()
        def blocked(server,index):
            state['cancel'].set()
            release.wait(3)
        with streaming(blocked) as (cfg,calls):
            try:
                start=time.monotonic()
                with self.assertRaisesRegex(StructuredOutputError,'取消'):
                    ask(cfg,state,[])
                self.assertLess(time.monotonic()-start,1.5)
                self.assertEqual(len(calls),1)
            finally:
                release.set()

    def test_cancellation_does_not_wait_for_blocked_response_close(self):
        from harness.model_control import ResearchRequest
        state = job()
        control = ResearchRequest(HarnessConfig(), state)
        release, closing, finished = threading.Event(), threading.Event(), threading.Event()

        class BlockedResponse:
            def close(self):
                closing.set()
                release.wait(4)

        def operation():
            control.response = BlockedResponse()
            state['cancel'].set()
            release.wait(4)
            finished.set()

        try:
            start = time.monotonic()
            with self.assertRaisesRegex(StructuredOutputError, '取消'):
                control.attempt(operation)
            self.assertLess(time.monotonic() - start, 1.5)
            self.assertTrue(closing.wait(1))
            self.assertEqual(state['model_requests'], 1)
        finally:
            release.set()
            self.assertTrue(finished.wait(1))

    def test_single_deadline_covers_retries_and_heartbeats(self):
        def reply(server,index):
            if index==1:
                server.send_error(503)
                return
            server.start_stream()
            for _ in range(160):
                server.wfile.write(b': heartbeat\n\n')
                time.sleep(.02)
        with streaming(reply) as (cfg,calls):
            state=job()
            cfg=replace(cfg,request_timeout=.8,llm_retry_backoff_initial_ms=480)
            start=time.monotonic()
            with self.assertRaisesRegex(StructuredOutputError,'总时限') as exc:
                ask(cfg,state,[])
            self.assertLess(time.monotonic()-start,1.2)
            self.assertEqual(len(calls),2)
            self.assertEqual(state['model_requests'],2)
            self.assertIn('流式',str(exc.exception))

    def test_structured_partial_repair_keeps_the_original_deadline(self):
        from harness.client import chat_completion, build_wire_extra
        from harness.structured_output import generate_json, structured_scope, reserve_request
        def reply(server,index):
            server.start_stream()
            if index == 1:
                server.chunk({'content':'{bad}'}, 'stop')
                return
            for _ in range(100):
                server.chunk({'reasoning_content':'fixture'})
                time.sleep(.02)
        with streaming(reply) as (cfg,calls), build_client(cfg) as client:
            state=job()
            reserve_request(state)
            cfg=replace(cfg,base_url='https://api.deepseek.com/v1',request_timeout=.5)
            with structured_scope(state,'report'), self.assertRaisesRegex(StructuredOutputError,'总时限'):
                generate_json(client,cfg,'fixture','fixture',chat_completion,build_wire_extra)
            self.assertEqual(len(calls),2)
            self.assertEqual(state['model_requests'],2)
            self.assertEqual(state['format_recoveries'],1)

    def test_cancel_during_retry_wait(self):
        state=job()
        def unavailable(request,index):
            threading.Timer(.1,state['cancel'].set).start()
            return 503,{'message':'private-body'}
        with endpoint(unavailable) as (target,calls,cfg):
            cfg.llm_retry_backoff_initial_ms=3000
            start=time.monotonic()
            with self.assertRaisesRegex(StructuredOutputError,'取消'):
                run(target,state)
            self.assertLess(time.monotonic()-start,1.5)
            self.assertEqual(len(calls),1)

    def test_refusal_and_visible_partial_are_not_replayed(self):
        for delta,expected,why in [({'refusal':'private-body'},[],'拒答'),({'content':'partial'},['partial'],'未自动重放')]:
            def reply(server,index):
                server.start_stream()
                server.chunk(delta)
            with streaming(reply) as (cfg,calls):
                pieces=[]
                with self.assertRaisesRegex(StructuredOutputError,why) as exc:
                    ask(cfg,job(),pieces)
                self.assertNotIn('private-body',str(exc.exception))
                self.assertEqual(pieces,expected)
                self.assertEqual(len(calls),1)

    def test_no_redirect_or_switch_while_running(self):
        from assistant_web import Bridge
        def redirect(server,index):
            server.send_response(307)
            server.send_header('Location','/other')
            server.end_headers()
        with streaming(redirect) as (cfg,calls):
            with self.assertRaisesRegex(StructuredOutputError,'307'):
                ask(cfg,job(),[])
            self.assertEqual(len(calls),1)
        bridge=Bridge.__new__(Bridge)
        bridge._lock=threading.RLock()
        bridge.busy=False
        bridge._research_jobs={};bridge._paper_jobs={}
        for jobs in (bridge._research_jobs,bridge._paper_jobs):
            jobs['busy']={'status':'cancelling'}
            self.assertFalse(bridge.save_config(base_url='https://other.invalid',api_key='fixture',model='test')['ok'])
            jobs.clear()


if __name__=='__main__':unittest.main(verbosity=2)
