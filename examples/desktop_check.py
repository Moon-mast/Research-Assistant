"""Offline regression for desktop settings, memory, tasks and Git."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ['HARNESS_ENV_FILE'] = str(Path(tempfile.gettempdir()) / 'harness-test-no-env')
from assistant_web import Bridge
from harness.config import HarnessConfig
from harness.desktop import DesktopStore, git_snapshot
from harness.client import build_wire_extra

class DesktopCheck(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1] / 'build')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = DesktopStore(self.root / 'state')
        self.bridge = Bridge(self.store)
        self.cfg = HarnessConfig(base_url='http://127.0.0.1:1/v1', model='mock')
        self.bridge._ensure_engine(self.cfg)

    def test_settings_restart_and_key_encryption(self):
        b = self.bridge
        r = b.save_config(base_url='https://example.invalid/v1', model='mock', api_key='secret-test-key', persist=True,
                          advanced={'llm_reasoning_effort':'medium', 'context_budget_tokens':32000})
        self.assertTrue(r['ok'], r)
        self.assertNotIn('secret-test-key', (self.store.root/'connection.json').read_text())
        restored = Bridge(self.store)
        info = restored.boot()
        self.assertEqual(restored.config.api_key, 'secret-test-key')
        self.assertEqual(info['reasoning'], 'medium')
        self.assertEqual(info['context_budget'], 32000)
        self.assertNotIn('secret-test-key', str(info))

    def test_preferences_and_workspace_restart(self):
        b=self.bridge
        b.set_folder(str(self.root))
        b.save_preferences({'theme':'dark','font_size':18,'proactive':False})
        other=Bridge(self.store)
        other.config=self.cfg
        info=other.boot()
        self.assertEqual(info['preferences']['font_size'],18)
        self.assertEqual(info['ws'],str(self.root.resolve()))
        self.assertFalse(other.preferences['proactive'])

    def test_invalid_values_do_not_mutate_config(self):
        for values in [{'max_iterations':0},{'request_timeout':-2},{'context_budget_tokens':1.5},{'llm_reasoning_effort':'bad'}]:
            r=self.bridge.save_config(base_url=self.cfg.base_url,model='mock',advanced=values)
            self.assertFalse(r['ok'],r)
        self.assertIs(self.bridge.config,self.cfg)
        self.assertFalse(self.bridge.save_preferences({'font_size':200})['ok'])

    def test_model_change_preserves_conversation_and_archive(self):
        b=self.bridge
        b.engine.messages=[{'role':'user','content':'prior question'}]
        b.engine._archive=[{'role':'user','content':'archived'}]
        b.engine._ensure_recall_tool()
        b.engine.inject_system('custom loaded skill')
        b.save_config(base_url=self.cfg.base_url,model='new-model')
        self.assertIn({'role':'user','content':'prior question'},b.engine.messages)
        self.assertIn('custom loaded skill',b.engine._extra_system)
        self.assertIn('recall_history',b.engine._by_name)

    def test_memory_scope_edit_delete_restart(self):
        b=self.bridge
        self.assertFalse(b.memory_save('project note')['ok'])
        b.set_folder(str(self.root))
        b.memory_save('project note')
        b.memory_save('global preference','global')
        entries=b.memory_list()['items']
        b.memory_save('updated project note','project',entries[0]['id'])
        self.assertEqual(len(b.memory_list()['items']),2)
        elsewhere=self.root/'elsewhere';elsewhere.mkdir()
        b.set_folder(str(elsewhere))
        self.assertEqual([m['text'] for m in b.memory_list()['items']],['global preference'])
        self.assertFalse(b.memory_delete(entries[0]['id'])['ok'])
        b.memory_delete(entries[1]['id'])
        self.assertEqual(b.memory_list()['items'],[])
        b.set_folder(str(self.root))
        self.assertEqual(b.memory_list()['items'][0]['text'],'updated project note')
        self.assertTrue(b.engine._by_name['remember'].confirm)

    def test_memory_injection_and_disable(self):
        b=self.bridge
        b.memory_save('Use Chinese','global')
        with patch.object(b.engine,'run',return_value='done'):
            b._work('task')
            self.assertIn('Use Chinese',b.engine._extra_system[-1])
            b.save_preferences({'memory_enabled':False})
            b._work('second task')
            self.assertTrue(b.engine._extra_system[-1].endswith('[]'))
        self.assertEqual(len(b.task_list()['items']),2)
        self.assertTrue(all(t['status']=='completed' for t in b.task_list()['items']))

    def test_running_tasks_recover_as_interrupted(self):
        self.store.task('incomplete task')
        other=Bridge(self.store)
        self.assertEqual(other.task_list()['items'][0]['status'],'interrupted')
        self.assertFalse(other.busy)

    def test_deleted_memory_does_not_survive_new_chat(self):
        b=self.bridge
        b.memory_save('obsolete preference','global')
        with patch.object(b.engine,'run',return_value='done'):
            b._work('first task')
            ident=b.memory_list()['items'][0]['id']
            b.memory_delete(ident)
            b.clear()
            b._work('new task')
        self.assertNotIn('obsolete preference','\n'.join(b.engine._extra_system))

    def test_busy_rejects_state_changes(self):
        b=self.bridge;b.busy=True
        self.assertFalse(b.clear()['ok'])
        self.assertFalse(b.memory_save('no','global')['ok'])
        self.assertFalse(b.save_preferences({'proactive':False})['ok'])
        self.assertIn('正在执行',b.set_folder(str(self.root)))

    def test_wire_protocols(self):
        self.assertEqual(build_wire_extra(HarnessConfig(model='gpt-4o-mini')), {})
        extra=build_wire_extra(HarnessConfig(model='o3',llm_reasoning_effort='medium'))
        self.assertEqual(extra,{'reasoning_effort':'medium'})
        deep=build_wire_extra(HarnessConfig(base_url='https://api.deepseek.com/v1',llm_reasoning_effort='high'))
        self.assertEqual(deep['output_config'],{'effort':'high'})
        self.assertNotIn('reasoning_effort',deep)
        self.assertNotIn('thinking',build_wire_extra(HarnessConfig(base_url='https://evil.invalid/deepseek',model='mock')))

    def test_models_saved_key_and_loopback_proxy_bypass(self):
        import json
        seen=[]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_GET(self):
                seen.append((self.path,self.headers.get('Authorization')))
                body=json.dumps({'object':'list','data':[{'id':m,'object':'model'} for m in ['remote-b','remote-a','remote-b']]}).encode()
                self.send_response(200);self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        base=f'http://127.0.0.1:{server.server_port}/v1'
        self.bridge.config=HarnessConfig(base_url=base,api_key='test-saved-key')
        with patch.dict(os.environ,{'HTTP_PROXY':'http://127.0.0.1:1','HTTPS_PROXY':'http://127.0.0.1:1','NO_PROXY':''}):
            result=self.bridge.list_models(base+'/', '')
        self.assertTrue(result['ok'],result)
        self.assertEqual(result['models'],['remote-b','remote-a'])
        self.assertEqual(seen,[('/v1/models','Bearer test-saved-key')])

    def test_models_do_not_reuse_key_for_other_endpoint(self):
        self.bridge.config=HarnessConfig(base_url='https://first.invalid/v1',api_key='saved-test-key')
        with patch('harness.providers.fetch_remote_models') as fetch:
            result=self.bridge.list_models('https://other.invalid/v1','')
        self.assertFalse(result['ok']);fetch.assert_not_called()

    def test_empty_model_list_is_not_reported_as_success(self):
        with patch('harness.providers.fetch_remote_models',return_value=[]):
            self.assertFalse(self.bridge.list_models(self.cfg.base_url,'')['ok'])

    def test_drive_picker_and_root_parent(self):
        with patch('os.listdrives',return_value=['C:\\','D:\\'],create=True):
            drives=self.bridge.list_dir('::drives::')
        self.assertEqual([e['path'] for e in drives['entries']],['C:\\','D:\\'])
        self.assertEqual(self.bridge.list_dir(self.root.anchor)['parent'],'::drives::')

    def test_assistance_policy_replaces_old_question_first_guidance(self):
        b=self.bridge
        b.engine.inject_system('主动协助模式：先反问用户的目标')
        b.save_preferences({'proactive':False})
        b.save_preferences({'proactive':True})
        rules=[s for s in b.engine._extra_system if s.startswith('主动协助模式')]
        self.assertEqual(len(rules),1)
        self.assertIn('问题明确时直接回答',rules[0])
        self.assertIn('不要先反问',rules[0])
        with patch.object(b.engine,'run',return_value='直接给出答案'):
            b._work('请解释梯度下降')
        self.assertIn('直接给出答案',b.task_list()['items'][0]['result'])

    def test_git_real_repository_without_mutation(self):
        repo=self.root/'repo';repo.mkdir()
        def git(*args):
            return subprocess.run(['git',*args],cwd=repo,check=True,capture_output=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        git('init')
        self.assertTrue(git_snapshot(str(repo))['ok'])
        (repo/'sample.txt').write_text('before\n')
        git('add','sample.txt')
        git('-c','user.name=Local Test','-c','user.email=test@example.invalid','-c','commit.gpgsign=false','commit','-m','initial')
        (repo/'sample.txt').write_text('after\n')
        index=(repo/'.git/index').read_bytes()
        result=git_snapshot(str(repo))
        self.assertTrue(result['ok'],result)
        self.assertIn('+after',result['diff'])
        self.assertIn('initial',result['log'])
        self.assertEqual(index,(repo/'.git/index').read_bytes())
        self.assertFalse(git_snapshot(str(repo/'missing'))['ok'])

if __name__=='__main__':unittest.main(verbosity=2)
