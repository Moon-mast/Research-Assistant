"""Real protocol transport and desktop routing, using an isolated stdio fixture."""
import json,os,sys,tempfile,time,unittest,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
os.environ['HARNESS_ENV_FILE']=str(ROOT/'build/no-codex-test-env')
from assistant_web import Bridge
from harness.codex_runtime import CodexRuntime
from harness.desktop import DesktopStore
from harness.config import HarnessConfig
class CodexCheck(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(dir=ROOT/'build');self.addCleanup(self.tmp.cleanup)
  self.root=Path(self.tmp.name);self.project=self.root/'project';self.project.mkdir()
  self.store=DesktopStore(self.root/'state');self.b=Bridge(self.store)
  self.b._ensure_engine(HarnessConfig(base_url='http://127.0.0.1:1/v1',model='fake'))
  self.runtime=CodexRuntime(self.root/'runtime',self.b._codex_event,command=[sys.executable,'-u',str(ROOT/'examples/codex_fake_server.py')])
  self.b._codex_runtime=self.runtime;self.addCleanup(self.runtime.close)
  self.b.save_preferences({'engine':'codex'});self.b.conversation_new(str(self.project))
 def wait(self,fn):
  end=time.monotonic()+5
  while time.monotonic()<end:
   if fn():return
   time.sleep(.02)
  self.fail('timed out')
 def test_transport_handshake_and_unknown_error(self):
  self.assertEqual(self.runtime.start()['userAgent'],'fixture-codex')
  self.assertEqual(self.runtime.call('model/list')['data'][0]['id'],'fixture-model')
  with self.assertRaisesRegex(RuntimeError,'does not implement'):self.runtime.call('unknown')
 def test_streaming_finishes_and_persists(self):
  r=self.b.chat('hello');self.assertTrue(r['ok'],r)
  self.wait(lambda:self.b._conversation['status']=='completed')
  self.assertIn('Fixture answer: hello',str(self.b._conversation['transcript']))
  events=self.b.pull()['events'];self.assertTrue(any(e.get('method')=='item/agentMessage/delta' for e in events))
  self.assertEqual(self.b._conversation['token_usage']['total']['totalTokens'],42)
 def test_parallel_threads_switch_without_interrupting(self):
  self.b.chat('slow first');first=self.b._conversation['id']
  self.assertTrue(self.b.conversation_new(str(self.project))['ok'])
  self.b.chat('second');second=self.b._conversation['id']
  self.assertTrue(self.b.conversation_open(first)['ok'])
  self.assertEqual(self.b._conversation['status'],'running')
  self.wait(lambda:self.store.conversation(first)['status']=='completed' and self.store.conversation(second)['status']=='completed')
  self.assertNotIn('answer: second',str(self.store.conversation(first)['transcript']))
  self.assertIn('answer: second',str(self.store.conversation(second)['transcript']))
 def test_interrupt_waits_for_actual_completion(self):
  self.b.chat('slow stop');self.wait(lambda:list(self.b._codex_turns.values())[0]!='pending')
  self.assertTrue(self.b.codex_interrupt()['ok'])
  self.wait(lambda:self.b._conversation['status']=='interrupted')
  self.assertFalse(self.b.pull()['busy'])
 def test_approval_does_not_auto_accept(self):
  self.b.chat('approval task');self.wait(lambda:bool(self.runtime.requests))
  req=next(iter(self.runtime.requests));self.assertTrue(self.b.pull()['busy'])
  self.assertTrue(self.b.codex_reply(req,'accept')['ok'])
  self.wait(lambda:self.b._conversation['status']=='completed')
  self.assertFalse(self.runtime.requests)
 def test_fork_archive_and_terminal(self):
  self.b.chat('first');self.wait(lambda:self.b._conversation['status']=='completed')
  original=self.b._conversation['id'];r=self.b.conversation_fork();self.assertTrue(r['ok'],r)
  self.assertNotEqual(self.b._conversation['id'],original)
  self.assertEqual(self.b._conversation['parent_id'],original)
  self.assertTrue(self.b.conversation_update(original,{'archived':True})['ok'])
  result=self.b.codex_terminal_start('echo fixture');self.assertTrue(result['ok'],result)
  self.wait(lambda:any(e.get('method')=='terminal/completed' for e in self.b.events))
 def test_editor_conflicts_and_boundary(self):
  file=self.project/'sample.py';file.write_text('before\n')
  r=self.b.workspace_read('sample.py');file.write_text('external\n')
  self.assertFalse(self.b.workspace_save('sample.py','overwrite',r['sha256'])['ok'])
  self.assertEqual(file.read_text(),'external\n')
  self.assertFalse(self.b.workspace_read('../outside')['ok'])
 def test_attachments_and_multimodal_contract(self):
  text=self.root/'notes.txt';text.write_text('attachment text '*2000)
  r=self.b.attachment_import([str(text)]);self.assertTrue(r['ok'],r)
  ident=r['items'][0]['id'];page=self.b.attachment_read(ident)
  self.assertEqual(len(page['text']),12000)
  self.assertGreater(page['total_chars'],page['next_offset'])
  native,images,codex=self.b._prepare_attachments([ident]);self.assertIn('attachment text',native)
  self.assertTrue(codex and codex[0]['type']=='text')
 def test_duplicate_start_does_not_release_other_start_claim(self):
  ident=self.b._conversation['id'];self.b._codex_starting.add(ident)
  self.assertFalse(self.b.chat('duplicate')['ok'])
  self.assertIn(ident,self.b._codex_starting)
  self.assertFalse(self.b.codex_review()['ok'])
  self.assertIn(ident,self.b._codex_starting)
 def test_review_rpc_error_clears_running_state(self):
  result=self.b.codex_review()
  self.assertFalse(result['ok'])  # The fixture intentionally has no review/start.
  self.assertEqual(self.b._conversation['status'],'failed')
  self.assertFalse(self.b.pull()['busy'])
  self.assertEqual(self.b.notifications_list()['items'][0]['status'],'failed')
 def test_git_stage_commit_branch_worktree(self):
  def git(*args):return subprocess.run(['git',*args],cwd=self.project,check=True,capture_output=True)
  git('init');git('config','user.name','Test');git('config','user.email','test@example.invalid');git('config','commit.gpgsign','false')
  (self.project/'a.txt').write_text('one')
  self.assertTrue(self.b.git_action('stage',['a.txt'])['ok'])
  self.assertTrue(self.b.git_action('commit',value='initial')['ok'])
  self.assertTrue(self.b.git_action('branch',value='codex/test')['ok'])
  r=self.b.git_action('worktree_create',value='codex/isolated');self.assertTrue(r['ok'],r)
  self.assertTrue(Path(r['path'],'a.txt').is_file())
  self.assertFalse(self.b.git_action('stage',['../outside'])['ok'])
if __name__=='__main__':unittest.main(verbosity=2)
