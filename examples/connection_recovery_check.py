"""Offline connection recovery, redaction and retry-budget regressions."""
import json
import os
from pathlib import Path
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import Mock,patch

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from harness.client import build_client,chat_completion,connection_error_message,ModelConnectionError,_can_recover_direct
from harness.config import HarnessConfig
from openai import APIConnectionError,InternalServerError
from openai.types.chat import ChatCompletion


def response():
    return ChatCompletion.model_validate({'id':'test','object':'chat.completion','created':0,'model':'test','choices':[{'index':0,'message':{'role':'assistant','content':'OK'},'finish_reason':'stop'}]})


def connection_error():
    error=APIConnectionError(request=SimpleNamespace(url='https://api.deepseek.com/v1'))
    error.__cause__=OSError('[SSL: UNEXPECTED_EOF_WHILE_READING] private-test-key')
    return error


class ConnectionCheck(unittest.TestCase):
    def test_paper_json_uses_stream_for_official_deepseek_only(self):
        from contextlib import nullcontext
        from harness.paper_workspace import PaperWorkspaceMixin
        result=response();result.choices[0].message.content='{"ok":true}'
        for base,streamed in (('https://api.deepseek.com/v1',True),('http://127.0.0.1:18080/v1',False)):
            target=SimpleNamespace(config=HarnessConfig(base_url=base,model='test'),_media_client=lambda:nullcontext(SimpleNamespace()))
            with patch('harness.client.chat_completion',return_value=result) as call:
                self.assertEqual(PaperWorkspaceMixin._paper_json(target,'fixture'),{'ok':True})
            self.assertEqual(call.call_args.kwargs['on_delta'] is not None,streamed)

    def test_recovery_only_for_official_host_and_implicit_local_proxy(self):
        with patch.dict(os.environ,{},clear=True),patch('harness.client.getproxies',return_value={'https':'http://127.0.0.1:7890'}),patch('harness.client.proxy_bypass',return_value=False):
            self.assertTrue(_can_recover_direct('https://api.deepseek.com/v1'))
            for url in ('http://api.deepseek.com','https://api.deepseek.com.evil/v1','https://other.example/v1','http://127.0.0.1:18080/v1'):
                self.assertFalse(_can_recover_direct(url))
            with patch.dict(os.environ,{'HTTPS_PROXY':'http://127.0.0.1:7890'}):self.assertFalse(_can_recover_direct('https://api.deepseek.com/v1'))
        with patch.dict(os.environ,{},clear=True),patch('harness.client.getproxies',return_value={'https':'http://corporate.example:8080'}):
            self.assertFalse(_can_recover_direct('https://api.deepseek.com/v1'))

    def test_single_application_retry_uses_recovery_and_closes_client(self):
        fallback=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=Mock(return_value=response()))))
        class Managed:
            def __enter__(self):return fallback
            def __exit__(self,*args):options['http_client'].close();closed.append(True)
        options={};closed=[]
        def clone(**kw):options.update(kw);return Managed()
        create=Mock(side_effect=connection_error())
        client=SimpleNamespace(base_url='https://api.deepseek.com/v1',api_key='private-test-key',_harness_direct_recovery=True,
            chat=SimpleNamespace(completions=SimpleNamespace(create=create)),with_options=Mock(side_effect=clone))
        with patch('harness.client.time.sleep'):
            result=chat_completion(client,messages=[],tools=[],model='test',temperature=None,retry_max=1)
        self.assertEqual(result.choices[0].message.content,'OK');self.assertEqual(create.call_count,1);self.assertEqual(fallback.chat.completions.create.call_count,1)
        self.assertEqual(options['max_retries'],0);self.assertFalse(options['http_client']._trust_env);self.assertEqual(closed,[True])

    def test_exhausted_connection_error_is_actionable_and_redacted(self):
        client=SimpleNamespace(base_url='https://api.deepseek.com/v1',api_key='private-test-key',chat=SimpleNamespace(completions=SimpleNamespace(create=Mock(side_effect=connection_error()))))
        with self.assertRaises(ModelConnectionError) as captured:
            chat_completion(client,messages=[],tools=[],model='test',temperature=None,retry_max=0)
        message=str(captured.exception);self.assertIn('HTTPS',message);self.assertIn('api.deepseek.com',message);self.assertNotIn('private-test-key',message)
        timeout=TimeoutError('connect timed out');self.assertIn('超时',connection_error_message(timeout,'https://api.deepseek.com'))

    def test_sdk_hidden_retries_disabled_and_local_proxy_bypass(self):
        calls=[]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                calls.append(self.path);self.rfile.read(int(self.headers['Content-Length']))
                body=b'{"error":{"message":"fixture unavailable","type":"server_error"}}'
                self.send_response(503);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            cfg=HarnessConfig(base_url=f'http://127.0.0.1:{server.server_port}/v1',api_key='fake')
            with patch.dict(os.environ,{'HTTP_PROXY':'http://127.0.0.1:1','HTTPS_PROXY':'http://127.0.0.1:1'}),build_client(cfg) as client:
                self.assertEqual(client.max_retries,0)
                with self.assertRaises(InternalServerError):chat_completion(client,messages=[{'role':'user','content':'fixture'}],tools=[],model='test',temperature=None,retry_max=0)
            self.assertEqual(calls,['/v1/chat/completions'])
        finally:server.shutdown();server.server_close()


if __name__=='__main__':unittest.main(verbosity=2)
