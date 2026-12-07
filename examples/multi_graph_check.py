"""Twenty real PDFs, graph algorithms, request budgets and novelty evidence guards."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(Path(__file__).parent))
from assistant_web import Bridge
from harness.desktop import DesktopStore
from harness.research_graph import citation_network
from harness.research_budget import MAX_REQUESTS
from multi_fixture import create_collection
from paper_fixture import model_answer


class MultiCheck(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=ROOT/'build');self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.b=Bridge(DesktopStore(self.root/'data'));self.addCleanup(self.b._shutdown)
        self.paths=create_collection(self.root/'papers');result=self.b.research_import(self.paths)
        state=self.wait(result['job_id']);self.assertEqual(state['status'],'completed');self.assertTrue(state['result']['network_report_id']);self.ids=[self.b.paper_import(p)['id'] for p in self.paths]

    def wait(self,ident):
        end=time.monotonic()+30
        while time.monotonic()<end:
            job=self.b.research_job(ident)['job']
            if job['status'] not in ('running','cancelling'):return job
            time.sleep(.02)
        self.fail('job timeout')

    def test_twenty_pdfs_network_algorithms_and_no_intro_false_edge(self):
        graph=citation_network([self.b._paper_record(i) for i in self.ids]);self.assertEqual(len(graph['nodes']),20);self.assertEqual(len(graph['edges']),37)
        first=next(n for n in graph['nodes'] if n['id']==self.ids[0]);self.assertEqual(first['in_degree'],19);self.assertIn(self.ids[0],graph['core_ids'])
        self.assertFalse(any(e['source']==self.ids[0] for e in graph['edges']))
        self.assertAlmostEqual(sum(n['rank'] for n in graph['nodes']),1)
        self.assertGreater(next(n for n in graph['nodes'] if n['id']==self.ids[5])['betweenness'],0)
        self.assertEqual(next(n for n in graph['nodes'] if n['id']==self.ids[-1])['role'],'局部叶节点')
        chain=[{'id':str(i),'title':'Chain '+str(i),'arxiv_id':'2401.'+str(20000+i),'blocks':[{'id':'p1b1','page':1,'text':'References\n'+('arXiv:2401.'+str(19999+i) if i else 'External work')}]} for i in range(4)]
        computed=citation_network(chain)
        # Closed-form stationary solution for a four-node directed chain, damping .85.
        coefficients=[3.186625,2.5725,1.85,1]
        for i,node in enumerate(computed['nodes']):
            self.assertAlmostEqual(node['rank'],coefficients[i]/sum(coefficients),places=8)
            self.assertAlmostEqual(node['betweenness'],1/3 if i in (1,2) else 0,places=8)
        with patch.object(self.b,'_paper_json',side_effect=AssertionError('graph must not call model')):
            state=self.wait(self.b.research_multi_run(self.ids,full=False)['job_id'])
        self.assertEqual(state['status'],'completed',state)

    def test_full_twenty_paper_pipeline_exports_and_latest_failure(self):
        plan=self.b.research_multi_preview(self.ids,'graph reasoning',True,True);self.assertTrue(plan['ok'],plan);self.assertLessEqual(plan['requests'],MAX_REQUESTS)
        sizes=[]
        def model(prompt):sizes.append(len(prompt.encode("utf-8")));return json.loads(model_answer(prompt))
        with patch.object(self.b,'_paper_json',side_effect=model),patch.object(self.b,'_multi_latest',side_effect=OSError('fixture offline')):
            started=self.b.research_multi_run(self.ids,'graph reasoning',True,True);job=self.wait(started['job_id'])
        self.assertEqual(job['status'],'completed',job);self.assertTrue(all(n<=9000 for n in sizes))
        report=self.b._research_report(job['result']['report_id']);self.assertEqual(len(report['citation_graph']['nodes']),20)
        self.assertEqual(len(report['stage_reports']),3);self.assertEqual(report['latest_check']['status'],'failed');self.assertEqual(len(report['future_coverage']),20)
        self.assertEqual(set(report['auto_exports']),{'pdf','docx'});self.assertTrue(all(Path(p).exists() for p in report['auto_exports'].values()))

        self.assertLessEqual(job['result']['model_requests'],plan['requests'])

    def test_reuse_and_duplicate_cleanup_preserves_unique_and_protected_results(self):
        rows=self.b.research_boot()['reports'];original=self.b._research_report(rows[0]['id'])
        reused=self.wait(self.b.research_multi_run(self.ids,full=False)['job_id'])
        self.assertEqual(reused['result']['report_id'],original['id'])
        self.assertEqual(len(self.b.research_boot()['reports']),1)
        duplicate=copy.deepcopy(original);duplicate.pop('id');self.b._research_save(duplicate)
        unique=copy.deepcopy(original);unique.pop('id');unique['sections'][0]['paragraphs'][0]['text']='人工编辑的不同结果';self.b._research_save(unique)
        pinned=copy.deepcopy(original);pinned.pop('id');pinned['keep']=True;self.b._research_save(pinned)
        linked=copy.deepcopy(original);linked.pop('id');self.b._research_save(linked)
        final=copy.deepcopy(original);final.pop('id');final.update(workflow='multi-study',stage_reports=[linked['id']]);self.b._research_save(final)
        preview=self.b.research_multi_cleanup();self.assertEqual(preview['count'],2)
        # Stale previews fail before deleting any result.
        self.b.research_keep_report(duplicate['id'],duplicate['revision'],True)
        self.assertFalse(self.b.research_multi_cleanup(preview['items'])['ok'])
        preview=self.b.research_multi_cleanup();self.assertEqual(preview['count'],1)
        self.assertEqual(self.b.research_multi_cleanup(preview['items'])['removed'],1)
        ids={r['id'] for r in self.b.research_boot()['reports']}
        self.assertNotIn(original['id'],ids)
        self.assertTrue({unique['id'],pinned['id'],linked['id'],final['id'],duplicate['id']}<=ids)
        self.assertEqual(len(self.b.papers_list()['items']),20)
        self.assertEqual(self.b.research_multi_cleanup()['count'],0)

    def test_compare_and_local_model_requests_are_bounded(self):
        from harness.config import HarnessConfig
        self.b.config=HarnessConfig(model='paper-assistant-1.5b');plan=self.b.research_preview('compare',self.ids,'Compare methods')
        self.assertTrue(plan['ok'],plan);self.assertGreater(plan['requests'],1)
        sizes=[]
        with patch.object(self.b,'_paper_json',side_effect=lambda p:(sizes.append(len(p.encode("utf-8"))) or json.loads(model_answer(p)))):
            started=self.b.research_run('compare',self.ids,'Compare methods');state=self.wait(started['job_id'])
        self.assertEqual(state['status'],'completed',state);self.assertTrue(all(n<=4500 for n in sizes))
        self.assertFalse(self.b.research_multi_preview(self.ids*2+['x']*20)['ok'])
        with self.assertRaisesRegex(ValueError,'调用上限'):
            self.b._research_call('test',{'cancel':threading.Event(),'model_requests':MAX_REQUESTS})

    def test_novelty_audit_removes_proven_existing_direction(self):
        local={'ref':'S1','paper_id':self.ids[0],'title':'Local','block_id':'p1b1','page':1,'quote':'Future work studies calibration.'}
        latest={'paper_id':'arxiv:2612.01234','paper_title':'Recent work','id':'abstract','page':0,'text':'We performed calibration experiments on Dataset B.','url':'https://arxiv.org/abs/2612.01234'}
        report={'title':'Ideas','sections':[{'heading':'Candidate','paragraphs':[{'text':'Run calibration experiments on Dataset B.','refs':['S1'],'proposal':True}],'table':None,'code':''}],'citations':[local],'rejected':0}
        answer={'verdict':'already_attempted','reason':'近期工作已完成这个实验。','evidence':[{'paper_id':latest['paper_id'],'block_id':'abstract','quote':latest['text']}]}
        with patch.object(self.b,'_paper_json',return_value=answer):result,audits=self.b._multi_audit(copy.deepcopy(report),[],[latest],{'cancel':threading.Event()})
        self.assertEqual(audits[0]['status'],'already_attempted');self.assertFalse(any(p['proposal'] for s in result['sections'] for p in s['paragraphs']))
        self.assertTrue(any(c.get('url') for c in result['citations']))
        answer['evidence'][0]['quote']='Invented unsupported result'
        with patch.object(self.b,'_paper_json',return_value=answer):result,audits=self.b._multi_audit(copy.deepcopy(report),[],[latest],{'cancel':threading.Event()})
        self.assertEqual(audits[0]['status'],'uncertain');self.assertTrue(any(p['proposal'] for s in result['sections'] for p in s['paragraphs']))

    def test_local_full_pipeline_and_large_hierarchical_material(self):
        from harness.config import HarnessConfig
        self.b.config=HarnessConfig(model='paper-assistant-1.5b');sizes=[]
        def model(prompt):sizes.append(len(prompt.encode("utf-8")));return json.loads(model_answer(prompt))
        with patch.object(self.b,'_paper_json',side_effect=model):
            state=self.wait(self.b.research_multi_run(self.ids,'graph reasoning',False,True)['job_id'])
        self.assertEqual(state['status'],'completed',state);self.assertTrue(all(n<=4500 for n in sizes))
        p=self.b._paper_record(self.ids[0]);b=p['blocks'][0];source={'paper_id':p['id'],'paper_title':p['title'],**b}
        report={'title':'Long intermediate report','sections':[{'heading':'Summary','paragraphs':[{'text':'Summary finding. '*180,'refs':['S1'],'proposal':False}],'table':None,'code':''}],
                'citations':[{'ref':'S1','paper_id':p['id'],'title':p['title'],'block_id':b['id'],'page':b['page'],'quote':b['text']}],'rejected':0}
        reports=[copy.deepcopy(report) for _ in range(60)];self.assertGreater(len(json.dumps(reports)),120000)
        with patch.object(self.b,'_paper_json',side_effect=model):
            reduced=self.b._research_reduce(reports,[source],{'cancel':threading.Event()},'Synthesize evidence')
        self.assertTrue(reduced['sections']);self.assertTrue(all(n<=4500 for n in sizes))

    def test_chinese_byte_budget_and_secondary_latest_source(self):
        from harness.research_budget import pack_rows
        source={'paper_id':'p','paper_title':'中文论文','id':'b','page':1,'text':'研究图谱中文识别。'*1000}
        batches=pack_rows([source],2000)
        self.assertEqual(''.join(r['text'] for batch in batches for r in batch),source['text'])
        self.assertTrue(all(len(json.dumps(batch,ensure_ascii=False).encode('utf-8'))<=2000 for batch in batches))
        raw=json.dumps([{'paper':{'id':'2612.01234','title':'Newest returned sample','summary':'Calibration evidence','publishedAt':'2026-12-04'}},
                        {'paper':{'id':'2212.01234','title':'Older sample','summary':'Earlier evidence','publishedAt':'2022-12-04'}}]).encode()
        with patch('harness.research_network.fetch_metadata',side_effect=[OSError('arxiv offline'),OSError('mirror offline'),raw]),patch('harness.research_multi.time.sleep'):
            rows=self.b._multi_latest('graph reasoning')
        self.assertEqual(rows[0]['published'],'2026-12-04');self.assertEqual(rows[0]['source'],'huggingface-search');self.assertIn('不保证',rows[0]['retrieval_note'])


if __name__=='__main__':unittest.main(verbosity=2)
