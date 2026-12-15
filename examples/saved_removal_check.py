"""Saved graph and API removal, with restart and in-flight guards."""
import copy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
from conversations_check import ConversationCheck
from paper_workspace_check import PaperCheck
from assistant_web import Bridge
from harness.config import HarnessConfig


class ApiRemovalCheck(ConversationCheck):
    def test_clear_removes_secret_and_suppresses_environment_after_restart(self):
        saved=self.b.save_config(None,'https://example.invalid/v1','fixture','old-test-key',None,False,True)
        self.assertTrue(saved['ok'],saved)
        self.assertTrue((self.store.root/'connection.json').exists())
        self.assertNotIn('old-test-key',(self.store.root/'connection.json').read_text())
        result=self.b.clear_saved_api()
        self.assertTrue(result['ok'],result)
        self.assertFalse(result['api_key_set']);self.assertFalse(result['has_engine'])
        self.assertEqual(result['base_url'],'');self.assertEqual(result['model'],'')
        self.assertFalse((self.store.root/'connection.json').exists())
        env=HarnessConfig(base_url='https://environment.invalid/v1',model='env-model',api_key='env-key')
        with patch.object(HarnessConfig,'from_env',return_value=env):
            other=Bridge(self.store);self.addCleanup(other._shutdown)
            info=other.boot();self.assertFalse(info['api_key_set']);self.assertFalse(info['has_engine'])
            other.conversation_new(str(self.a));self.assertIsNone(other.engine)
            self.assertRaises(ValueError,other._media_client)

    def test_resaving_connection_restores_chat_context(self):
        ident=self.b.conversation_new(str(self.a))['conversation']['id'];self.turn('keep context')
        self.assertTrue(self.b.clear_saved_api()['ok'])
        result=self.b.save_config(None,'http://127.0.0.1:1/v1','new-model','',None,False,True)
        self.assertTrue(result['ok'],result)
        self.assertEqual(self.b._conversation['id'],ident)
        self.assertIn('keep context',str(self.b.engine.messages))
        other=Bridge(self.store);self.addCleanup(other._shutdown)
        self.assertEqual(other.boot()['model'],'new-model')
        self.assertTrue(other.boot()['has_engine'])

    def test_clear_rejects_active_work_without_mutation(self):
        self.b.busy=True
        self.assertFalse(self.b.clear_saved_api()['ok'])
        self.assertFalse(self.store.read('connection_state',{}).get('cleared'))
        self.b.busy=False
        self.b._paper_jobs['running']={'status':'running'}
        try:self.assertFalse(self.b.clear_saved_api()['ok'])
        finally:self.b._paper_jobs.clear()


class GraphRemovalCheck(PaperCheck):
    def test_graph_removal_persists_and_keeps_pdf_and_import_record(self):
        paper=self.generate();paper['questions']=[{'id':'old-question','answer':'old answer'}];self.b._paper_save(paper)
        self.assertFalse(self.b.paper_delete_graph(self.ident,'stale-revision')['ok'])
        self.b._paper_jobs['old']={'paper_id':self.ident,'status':'completed','cancel':__import__('threading').Event()}
        result=self.b.paper_delete_graph(self.ident,paper['revision'])
        self.assertTrue(result['ok'],result)
        self.assertIsNone(result['paper']['graph']);self.assertEqual(result['paper']['questions'],[])
        self.assertFalse(self.b._paper_jobs)
        self.assertEqual((self.store_path/'paper-files'/f'{self.ident}.pdf').read_bytes(),self.file.read_bytes())
        other=Bridge(self.b.store);self.addCleanup(other._shutdown)
        self.assertIsNone(other.paper_open(self.ident)['paper']['graph'])
        self.assertTrue(other.paper_import(str(self.file))['existing'])
        self.assertFalse(other.papers_list()['items'][0]['has_graph'])

    @property
    def store_path(self):return self.b.store.root

    def test_delete_rejects_active_generation(self):
        paper=self.generate();before=copy.deepcopy(paper['graph'])
        self.b._paper_jobs['active']={'paper_id':self.ident,'status':'running','cancel':__import__('threading').Event()}
        self.assertFalse(self.b.paper_delete_graph(self.ident,paper['revision'])['ok'])
        self.assertEqual(self.b._paper_record(self.ident)['graph'],before)

    def test_delete_paper_removes_managed_files_and_keeps_original(self):
        paper=self.generate()
        original=self.file.read_bytes()
        result=self.b.paper_delete(self.ident,paper['revision'])
        self.assertTrue(result['ok'],result)
        self.assertFalse((self.store_path/'papers'/f'{self.ident}.json').exists())
        self.assertFalse((self.store_path/'paper-files'/f'{self.ident}.pdf').exists())
        self.assertEqual(self.file.read_bytes(),original)
        self.assertEqual(self.b.papers_list()['items'],[])
        other=Bridge(self.b.store);self.addCleanup(other._shutdown)
        self.assertFalse(other.paper_open(self.ident)['ok'])
        self.assertEqual(other.papers_list()['items'],[])

    def test_delete_paper_stale_and_running_guards(self):
        paper=self.b._paper_record(self.ident)
        self.assertFalse(self.b.paper_delete('../settings',paper['revision'])['ok'])
        self.assertFalse(self.b.paper_delete(self.ident,'old-revision')['ok'])
        self.b._paper_jobs['active']={'paper_id':self.ident,'status':'running','cancel':__import__('threading').Event()}
        self.assertFalse(self.b.paper_delete(self.ident,paper['revision'])['ok'])
        self.assertTrue((self.store_path/'paper-files'/f'{self.ident}.pdf').exists())

    def test_interrupted_paper_file_deletion_finishes_after_restart(self):
        paper=self.b._paper_record(self.ident)
        target=self.store_path/'paper-files'/f'{self.ident}.pdf'
        unlink=Path.unlink
        def locked(path,*args,**kwargs):
            if path==target:raise PermissionError('PDF in use')
            return unlink(path,*args,**kwargs)
        with patch.object(Path,'unlink',locked):
            result=self.b.paper_delete(self.ident,paper['revision'])
        self.assertTrue(result['ok'],result);self.assertTrue(result['warning'])
        self.assertFalse(self.b.paper_open(self.ident)['ok'])
        self.assertEqual(self.b.papers_list()['items'],[])
        other=Bridge(self.b.store);self.addCleanup(other._shutdown)
        self.assertFalse(target.exists())
        self.assertEqual(other.store.read('paper_deletions',[]),[])
        self.assertTrue(self.file.exists())


if __name__=='__main__':
    suite=unittest.TestSuite(cls(name) for cls in (ApiRemovalCheck,GraphRemovalCheck) for name in cls.__dict__ if name.startswith('test_'))
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(not result.wasSuccessful())
