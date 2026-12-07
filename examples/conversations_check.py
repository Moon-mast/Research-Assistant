"""Offline persistence and archive acceptance checks for project conversations."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ['HARNESS_ENV_FILE']=str(Path(tempfile.gettempdir())/'harness-test-no-env')
from assistant_web import Bridge
from harness.config import HarnessConfig
from harness.desktop import DesktopStore

class ConversationCheck(unittest.TestCase):
    def test_message_attachments_survive_restart_and_archive(self):
        file=self.root/'paper-notes.txt';file.write_text('source text',encoding='utf-8')
        item=self.b.attachment_import([str(file)])['items'][0]
        with patch.object(self.b.engine,'run',return_value='answer'):self.b._work('read file',[item['id']])
        ident=self.b._conversation['id']
        self.b.conversation_update(ident,{'archived':True})
        other=Bridge(self.store);other.config=self.cfg
        message=other.conversation_view(ident)['conversation']['transcript'][0]
        self.assertEqual(message['attachments'][0]['name'],'paper-notes.txt')
        self.assertNotIn('path',message['attachments'][0])
        self.store.write('attachments',[])
        self.assertEqual(other.conversation_view(ident)['conversation']['transcript'][0]['attachments'][0]['name'],'paper-notes.txt')

    def test_legacy_attachment_ids_resolve_in_history(self):
        file=self.root/'legacy.txt';file.write_text('source text',encoding='utf-8')
        item=self.b.attachment_import([str(file)])['items'][0]
        visible=self.b._visible_conversation({'transcript':[{'role':'user','content':'old','attachment_ids':[item['id']]}]})
        self.assertEqual(visible['transcript'][0]['attachments'][0]['name'],'legacy.txt')
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'build')
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.store=DesktopStore(self.root/'data')
        self.b=Bridge(self.store)
        self.cfg=HarnessConfig(base_url='http://127.0.0.1:1/v1',model='mock',api_key='secret-not-in-conversations')
        self.b._ensure_engine(self.cfg)
        self.a=self.root/'project A';self.a.mkdir()
        self.c=self.root/'project B';self.c.mkdir()

    def turn(self,text):
        engine=getattr(self.b.engine,'main',self.b.engine)
        def run(prompt):
            if not engine.messages:engine.messages=[{'role':'system','content':engine.system_prompt}]
            engine.messages.extend([{'role':'user','content':prompt},{'role':'assistant','content':'answer '+prompt}])
            return 'answer '+prompt
        with patch.object(self.b.engine,'run',side_effect=run):self.b._work(text)

    def test_projects_switch_restore_protocol_and_drafts(self):
        first=self.b.conversation_new(str(self.a))['conversation']['id']
        self.turn('alpha')
        self.b.engine._archive=[{'role':'user','content':'archived alpha'}]
        self.b.engine._digest_entries=['alpha digest']
        self.b.engine._ensure_recall_tool()
        self.b.conversation_draft(first,'unfinished alpha')
        second=self.b.conversation_new(str(self.c))['conversation']['id']
        self.assertEqual(self.b.engine.messages,[])
        self.turn('beta')
        restored=self.b.conversation_open(first)
        self.assertTrue(restored['ok'],restored)
        self.assertEqual(restored['draft'],'unfinished alpha')
        self.assertEqual(restored['ws'],str(self.a.resolve()))
        self.assertIn('alpha',str(self.b.engine.messages))
        self.assertNotIn('beta',str(self.b.engine.messages))
        self.assertIn('recall_history',self.b.engine._by_name)
        self.assertEqual(self.b.engine._digest_entries,['alpha digest'])
        self.assertEqual(len(self.b.conversation_list()['items']),2)
        self.assertEqual(self.store.conversation(second)['workspace'],str(self.c.resolve()))

    def test_restart_keeps_active_conversation_and_context(self):
        ident=self.b.conversation_new(str(self.a))['conversation']['id']
        self.turn('persistent question')
        self.b.conversation_draft(ident,'persistent draft')
        other=Bridge(self.store);other.config=self.cfg
        info=other.boot()
        self.assertEqual(info['conversation']['id'],ident)
        self.assertEqual(info['draft'],'persistent draft')
        self.assertIn('persistent question',str(other.engine.messages))
        self.assertNotIn('secret-not-in-conversations',json.dumps(info))
        self.assertNotIn('secret-not-in-conversations',(self.store.root/'conversations'/f'{ident}.json').read_text())

    def test_project_archive_restore_preserves_files_and_individual_archives(self):
        file=self.a/'keep.txt';file.write_text('untouched')
        first=self.b.conversation_new(str(self.a))['conversation']['id'];self.turn('first')
        self.b.conversation_update(first,{'archived':True})
        second=self.b.conversation_new(str(self.a))['conversation']['id'];self.turn('second')
        archived=self.b.project_archive(str(self.a))
        self.assertTrue(archived['ok'],archived)
        self.assertIsNone(archived['conversation'])
        self.assertNotIn(str(self.a),self.b.conversation_list()['projects'])
        self.assertEqual(self.b.conversation_list()['items'],[])
        self.assertEqual(self.b.project_list(True)['items'][0]['conversation_count'],2)
        self.assertEqual(file.read_text(),'untouched')
        self.assertFalse(self.b.conversation_new(str(self.a))['ok'])
        self.assertFalse(self.b.conversation_update(second,{'archived':False})['ok'])
        other=Bridge(self.store);other.config=self.cfg;other.boot()
        self.assertEqual(other.project_list(True)['items'][0]['workspace'],str(self.a))
        self.assertTrue(other.project_archive(str(self.a),False)['ok'])
        self.assertTrue(self.store.conversation(first)['archived'])
        self.assertFalse(self.store.conversation(second)['archived'])
        self.assertTrue(other.conversation_open(second)['ok'])
        self.assertIn('second',str(other.engine.messages))

    def test_project_archive_rejects_starting_task_without_partial_mutation(self):
        ident=self.b.conversation_new(str(self.a))['conversation']['id']
        self.b._codex_starting.add(ident)
        self.assertFalse(self.b.project_archive(str(self.a))['ok'])
        self.assertFalse(self.store.conversation(ident)['archived'])
        self.assertEqual(self.b.project_list(True)['items'],[])

    def test_native_fork_keeps_context_and_is_independent(self):
        parent=self.b.conversation_new(str(self.a))['conversation']['id'];self.turn('shared context')
        self.b.conversation_draft(parent,'parent draft')
        before=self.store.conversation(parent)
        result=self.b.conversation_fork()
        self.assertTrue(result['ok'],result)
        branch=result['conversation']['id']
        self.assertNotEqual(branch,parent)
        self.assertEqual(result['conversation']['parent_id'],parent)
        self.assertEqual(result['draft'],'')
        self.assertIn('shared context',str(self.b.engine.messages))
        self.turn('branch only')
        self.assertEqual(self.store.conversation(parent),before)
        self.b.conversation_open(parent)
        self.assertNotIn('branch only',str(self.b.engine.messages))
        self.assertEqual(self.b._conversation_draft(),'parent draft')
        self.b.conversation_open(branch)
        self.assertIn('branch only',str(self.b.engine.messages))

    def test_fork_from_other_thread_and_busy_guard(self):
        first=self.b.conversation_new(str(self.a))['conversation']['id'];self.turn('alpha')
        self.b.conversation_new(str(self.c));self.turn('beta')
        self.b.busy=True
        self.assertFalse(self.b.conversation_fork(first)['ok'])
        self.b.busy=False
        result=self.b.conversation_fork(first)
        self.assertTrue(result['ok'],result)
        self.assertEqual(result['ws'],str(self.a))
        self.assertIn('alpha',str(self.b.engine.messages))
        self.assertNotIn('beta',str(self.b.engine.messages))

    def test_offline_codex_archive_is_saved_locally(self):
        ident=self.b.conversation_new(str(self.a))['conversation']['id']
        record=self.store.conversation(ident);record.update(backend='codex',remote_id='offline-thread')
        self.store.save_conversation(record);self.b._conversation=record
        result=self.b.conversation_update(ident,{'archived':True})
        self.assertTrue(result['ok'],result)
        self.assertTrue(result['warning'])
        self.assertTrue(self.store.conversation(ident)['archived'])

    def test_archive_preview_restore_and_continue(self):
        ident=self.b.conversation_new(str(self.a))['conversation']['id']
        self.turn('keep entire conversation')
        before=self.store.conversation(ident)['engine_state']['main']['messages']
        result=self.b.conversation_update(ident,{'archived':True})
        self.assertTrue(result['ok']);self.assertIsNone(result['conversation'])
        self.assertEqual(self.b.conversation_list()['items'],[])
        self.assertEqual(self.b.conversation_list(True)['items'][0]['id'],ident)
        preview=self.b.conversation_view(ident)
        self.assertNotIn('engine_state',preview['conversation'])
        self.assertIn('answer keep',str(preview['conversation']['transcript']))
        self.assertFalse(self.b.conversation_open(ident)['ok'])
        self.b.conversation_update(ident,{'archived':False})
        self.b.conversation_open(ident)
        self.assertEqual(self.b.engine.messages,before)
        self.turn('continue')
        self.assertIn('keep entire conversation',str(self.b.engine.messages))
        self.assertIn('continue',str(self.b.engine.messages))

    def test_rename_pin_and_full_text_search(self):
        first=self.b.conversation_new(str(self.a))['conversation']['id'];self.turn('needle in full text')
        second=self.b.conversation_new(str(self.a))['conversation']['id'];self.turn('newer')
        self.b.conversation_update(first,{'title':'renamed','pinned':True})
        self.assertEqual(self.b.conversation_list()['items'][0]['id'],first)
        self.assertEqual(self.b.conversation_search('needle')['items'][0]['title'],'renamed')
        self.b.conversation_update(second,{'archived':True})
        self.assertTrue(self.b.conversation_search('newer')['items'][0]['archived'])
        self.assertEqual(len(self.b.conversation_list()['projects']),1)

    def test_busy_guards_and_invalid_ids(self):
        ident=self.b.conversation_new(str(self.a))['conversation']['id']
        self.b.busy=True
        self.assertFalse(self.b.conversation_new(str(self.c))['ok'])
        self.assertFalse(self.b.conversation_open(ident)['ok'])
        self.assertFalse(self.b.conversation_update(ident,{'archived':True})['ok'])
        self.b.busy=False
        self.assertFalse(self.b.conversation_view('../connection')['ok'])
        self.assertFalse(self.b.conversation_update(ident,{'title':''})['ok'])

    def test_tasks_archive_and_no_automatic_expiry(self):
        self.b.conversation_new(str(self.a));self.turn('archive task record')
        task=self.b.task_list()['items'][0]
        self.assertEqual(task['workspace'],str(self.a.resolve()))
        self.assertEqual(task['conversation_id'],self.b._conversation['id'])
        self.assertTrue(self.b.task_archive(task['id'])['ok'])
        self.assertEqual(self.b.task_list()['items'],[])
        self.assertEqual(self.b.task_list(True)['items'][0]['id'],task['id'])
        self.b.task_archive(task['id'],False)
        self.assertEqual(len(self.b.task_list()['items']),1)
        for n in range(51):self.store.task(str(n))
        self.assertEqual(len(self.store.read('tasks',[])),52)

    def test_old_tasks_migrate_once_without_guessing_project(self):
        self.store.write('conversation_migration',{})
        self.store.write('tasks',[{'id':'legacy','text':'old question','result':'old answer','status':'completed','updated':123,'steps':[]}])
        other=Bridge(self.store)
        rows=other.conversation_list()['items'];self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['workspace'],'')
        self.assertIn('old answer',str(other.conversation_view(rows[0]['id'])))
        again=Bridge(self.store)
        self.assertEqual(len(again.conversation_list()['items']),1)

    def test_unavailable_project_does_not_switch_active_context(self):
        first=self.b.conversation_new(str(self.a))['conversation']['id']
        self.turn('alpha')
        second=self.b.conversation_new(str(self.c))['conversation']['id']
        self.b.conversation_open(first)
        self.c.rmdir()
        result=self.b.conversation_open(second)
        self.assertFalse(result['ok'])
        self.assertEqual(self.b._conversation['id'],first)
        self.assertIn('alpha',str(self.b.engine.messages))

    def test_credential_setup_restores_conversation_loaded_without_engine(self):
        ident=self.b.conversation_new(str(self.a))['conversation']['id']
        self.turn('existing context')
        other=Bridge(self.store)
        with patch.object(HarnessConfig,'from_env',return_value=HarnessConfig(base_url='https://example.invalid/v1')):
            info=other.boot()
        self.assertFalse(info['has_engine'])
        self.assertEqual(info['conversation']['id'],ident)
        result=other.save_config(base_url=self.cfg.base_url,model='mock',api_key='')
        self.assertTrue(result['ok'],result)
        self.assertIn('existing context',str(other.engine.messages))

    def test_interrupted_conversation_status_is_persisted_for_sidebar(self):
        self.b.conversation_new(str(self.a))
        self.turn('interrupted task')
        self.b._conversation['status']='running'
        self.b._save_conversation()
        other=Bridge(self.store);other.config=self.cfg
        info=other.boot()
        self.assertEqual(info['conversation']['status'],'interrupted')
        self.assertEqual(info['conversations']['items'][0]['status'],'interrupted')

if __name__=='__main__':unittest.main(verbosity=2)
