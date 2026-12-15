"""Streaming assembly, permission routing and confirmed local archive cleanup."""
import json
import sys
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from conversations_check import ConversationCheck
from harness.client import chat_completion, PartialStreamError
from harness.codex_desktop import CodexDesktopMixin


class StreamCheck(unittest.TestCase):
    def run_stream(self, chunks, callback, **kw):
        from openai.types.chat import ChatCompletionChunk
        class Stream:
            def __iter__(self):
                for delta, finish in chunks:
                    yield ChatCompletionChunk.model_validate({'id': 'test', 'object': 'chat.completion.chunk', 'created': 0,
                        'model': 'test', 'choices': [{'index': 0, 'delta': delta, 'finish_reason': finish}]})
            def close(self): pass
        create = unittest.mock.Mock(return_value=Stream())
        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
        result = chat_completion(client, messages=[], tools=[], model='test', temperature=None, on_delta=callback, **kw)
        return result, create

    def test_incremental_text_and_tool_argument_assembly(self):
        pieces = []
        result, create = self.run_stream([
            ({'content': '中文🙂'}, None),
            ({'tool_calls': [{'index': 0, 'id': 'call-1', 'type': 'function', 'function': {'name': 'write_file', 'arguments': '{"pa'}}]}, None),
            ({'tool_calls': [{'index': 0, 'function': {'arguments': 'th":"a.txt"}'}}]}, 'tool_calls'),
        ], pieces.append)
        self.assertEqual(pieces, ['中文🙂'])
        call = result.choices[0].message.tool_calls[0]
        self.assertEqual(call.function.name, 'write_file')
        self.assertEqual(json.loads(call.function.arguments), {'path': 'a.txt'})
        self.assertEqual(create.call_count, 1)

    def test_partial_stream_does_not_retry(self):
        pieces = []
        with self.assertRaises(PartialStreamError):
            self.run_stream([({'content': 'partial'}, None)], pieces.append, retry_max=5)
        self.assertEqual(pieces, ['partial'])


class AccessCleanupCheck(ConversationCheck):
    def test_access_modes_scope_and_codex_params(self):
        self.b.conversation_new(str(self.a))
        record = self.b._conversation
        outside = self.root/'outside.txt'
        self.assertRaises(ValueError, self.b.ws._resolve, str(outside))
        for mode, reviewer, sandbox, approval in [('request','user','workspace-write','on-request'),
                ('auto','auto_review','workspace-write','on-request'),('full','user','danger-full-access','never')]:
            self.assertTrue(self.b.save_preferences({'access_mode':mode})['ok'])
            params = self.b._codex_thread_params(record)
            self.assertEqual((params['approvalsReviewer'],params['sandbox'],params['approvalPolicy']), (reviewer,sandbox,approval))
        self.assertEqual(self.b.ws._resolve(str(outside)), outside.resolve())
        self.assertTrue(self.b._confirm_handler('write_file',{'path':str(outside)}))
        self.b.save_preferences({'access_mode':'request'})
        self.assertRaises(ValueError,self.b.ws._resolve,str(outside))

    def test_auto_approval_allow_and_failure_falls_back_to_user(self):
        self.b.conversation_new(str(self.a))
        self.b.save_preferences({'access_mode':'auto'})
        with patch.object(self.b,'_review_approval',return_value={'decision':'allow','reason':'ordinary edit'}):
            self.assertTrue(self.b._confirm_handler('write_file',{}))
        answer = []
        with patch.object(self.b,'_review_approval',side_effect=ValueError('offline')):
            worker=threading.Thread(target=lambda:answer.append(self.b._confirm_handler('write_file',{})))
            worker.start()
            try:
                deadline=time.monotonic()+3
                while not self.b._pending and time.monotonic()<deadline:time.sleep(.01)
                self.assertTrue(self.b._pending)
                self.b.respond(next(iter(self.b._pending)),False,'keep file')
            finally:
                worker.join(3)
        self.assertEqual(answer,['keep file'])

    def test_cleanup_requires_fresh_confirmation_and_keeps_project_files(self):
        file=self.a/'keep.txt';file.write_text('keep project file')
        archived=self.b.conversation_new(str(self.a))['conversation']['id'];self.turn('delete archived')
        self.b.project_archive(str(self.a))
        kept=self.b.conversation_new(str(self.c))['conversation']['id'];self.turn('keep active')
        self.assertFalse(self.b.archive_cleanup('invented')['ok'])
        plan=self.b.archive_cleanup_preview()
        self.assertEqual(plan['counts'],{'projects':1,'conversations':1,'tasks':1})
        result=self.b.archive_cleanup(plan['token'])
        self.assertTrue(result['ok'],result)
        self.assertFalse((self.store.root/'conversations'/f'{archived}.json').exists())
        self.assertEqual(self.store.conversation(kept)['id'],kept)
        self.assertEqual(file.read_text(),'keep project file')
        self.assertEqual(self.b.project_list(True)['items'],[])
        self.assertEqual(len(self.store.read('tasks',[])),1)
        self.assertFalse(self.b.archive_cleanup(plan['token'])['ok'])

    def test_cleanup_rejects_changed_snapshot(self):
        ident=self.b.conversation_new(str(self.a))['conversation']['id'];self.turn('restore before cleanup')
        self.b.conversation_update(ident,{'archived':True})
        plan=self.b.archive_cleanup_preview()
        self.b.conversation_update(ident,{'archived':False})
        self.assertFalse(self.b.archive_cleanup(plan['token'])['ok'])
        self.assertTrue(self.store.conversation(ident))

    def test_cleanup_crash_before_commit_restores_records_on_restart(self):
        from harness.desktop import DesktopStore
        ident=self.b.conversation_new(str(self.a))['conversation']['id'];self.turn('preserve on interrupted commit')
        self.b.conversation_update(ident,{'archived':True})
        plan=self.b.archive_cleanup_preview()
        write=self.store.write
        def crash(name,value):
            write(name,value)
            if name=='conversations':raise KeyboardInterrupt('simulated crash')
        with patch.object(self.store,'write',side_effect=crash):
            self.assertRaises(KeyboardInterrupt,self.b.archive_cleanup,plan['token'])
        recovered=DesktopStore(self.store.root)
        self.assertTrue(recovered.conversation(ident)['archived'])
        self.assertEqual(recovered.conversation_list(True)[0]['id'],ident)
        self.assertFalse(list(self.store.root.glob('.archive-cleanup-*')))

    def test_cleanup_crash_after_commit_finishes_only_confirmed_deletion(self):
        from harness.desktop import DesktopStore
        ident=self.b.conversation_new(str(self.a))['conversation']['id'];self.turn('delete confirmed')
        self.b.conversation_update(ident,{'archived':True})
        plan=self.b.archive_cleanup_preview()
        unlink=Path.unlink
        def crash(path,*args,**kwargs):
            if path.name==ident+'.json' and path.parent.name.startswith('.archive-cleanup-'):
                raise KeyboardInterrupt('simulated crash')
            return unlink(path,*args,**kwargs)
        with patch.object(Path,'unlink',crash):
            self.assertRaises(KeyboardInterrupt,self.b.archive_cleanup,plan['token'])
        recovered=DesktopStore(self.store.root)
        self.assertEqual(recovered.conversation_list(True),[])
        self.assertFalse((self.store.root/'conversations'/f'{ident}.json').exists())
        self.assertFalse(list(self.store.root.glob('.archive-cleanup-*')))


if __name__ == '__main__':
    suite=unittest.TestSuite(cls(name) for cls in (StreamCheck,AccessCleanupCheck) for name in cls.__dict__ if name.startswith('test_'))
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(not result.wasSuccessful())
