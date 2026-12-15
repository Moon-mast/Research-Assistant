"""Native research retrieval, workflows, exports and migration tests."""
import json
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
from paper_workspace_check import PaperCheck
from paper_fixture import create_pdf,model_answer
from harness.research_core import retrieve,validate_report,citation_graph,make_chunks,MAX_RESEARCH_CHUNKS


class ResearchChunkLimitCheck(unittest.TestCase):
    def test_expanded_limit_preserves_all_blocks(self):
        paper={'id':'large','title':'Long paper','blocks':[
            {'id':str(i),'page':i+1,'text':'x'*6000} for i in range(MAX_RESEARCH_CHUNKS+1)]}
        for translate in (False,True):
            with self.subTest(translate=translate):
                chunks=make_chunks([paper],last=MAX_RESEARCH_CHUNKS,translate=translate)
                self.assertEqual(len(chunks),MAX_RESEARCH_CHUNKS)
                self.assertEqual(sum(len(b['text']) for c in chunks for b in c),MAX_RESEARCH_CHUNKS*6000)
                with self.assertRaisesRegex(ValueError,f'超过 {MAX_RESEARCH_CHUNKS} 块上限'):
                    make_chunks([paper],translate=translate)


class ResearchCheck(PaperCheck):
    def version_pair(self):
        other=self.root/'2601.01234v2.pdf';create_pdf(other,' New version content.')
        result=self.b.paper_import(str(other),research=True);self.assertTrue(result['ok'],result)
        first=self.b._paper_record(self.ident);second=self.b._paper_record(result['id'])
        for record,version in ((first,1),(second,2)):
            record.update(arxiv_id='2601.01234',version=version);self.b._paper_save(record)
        return first,second,other

    def test_versions_recommend_newest_keep_choice_and_originals(self):
        first,second,source=self.version_pair();report=self.b._research_save({'title':'Saved report','paper_ids':[first['id']]})
        groups=self.b.research_versions()['groups'];self.assertEqual(len(groups),1)
        group=groups[0];self.assertEqual(group['recommended_id'],second['id'])
        revisions={p['id']:p['revision'] for p in group['papers']}
        self.b._research_jobs['active']={'status':'running','paper_ids':[first['id']]}
        self.assertFalse(self.b.research_resolve_versions(group['key'],revisions,second['id'])['ok'])
        self.b._research_jobs.clear()
        result=self.b.research_resolve_versions(group['key'],revisions,second['id'])
        self.assertTrue(result['ok'],result);self.assertEqual(result['removed'],[first['id']])
        self.assertTrue(self.file.exists());self.assertTrue(source.exists());self.assertTrue(self.b._research_report(report['id']))
        self.assertEqual(self.b.research_versions()['groups'],[])
        with self.assertRaises(ValueError):self.b._paper_record(first['id'])

    def test_versions_keep_all_and_stale_revision_guards(self):
        import uuid
        first,second,_=self.version_pair();group=self.b.research_versions()['groups'][0]
        revisions={p['id']:p['revision'] for p in group['papers']}
        self.assertTrue(self.b.research_resolve_versions(group['key'],revisions)['ok'])
        self.assertEqual(self.b.research_versions()['groups'],[])
        self.assertEqual(len(self.b.research_versions(True)['groups']),1)
        from assistant_web import Bridge
        from harness.desktop import DesktopStore
        other=Bridge(DesktopStore(self.b.store.root));self.addCleanup(other._shutdown)
        self.assertEqual(other.research_versions()['groups'],[])
        second['revision']=uuid.uuid4().hex;self.b._paper_save(second)
        self.assertFalse(self.b.research_resolve_versions(group['key'],revisions,second['id'])['ok'])
        self.assertEqual(len(self.b.papers_list()['items']),2)

    def test_unknown_versions_do_not_claim_newer(self):
        _,second,_=self.version_pair();second['version']=0;self.b._paper_save(second)
        group=self.b.research_versions()['groups'][0];self.assertFalse(group['recommended_id'])

    def test_search_mirror_and_failure_cache(self):
        from io import BytesIO
        xml=b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/abs/2601.00001</id><title>Agent fixture</title><summary>Agent research.</summary></entry></feed>'
        with patch('harness.research_discovery.fetch_metadata',side_effect=[OSError('SSL EOF'),xml]) as fetch,patch('harness.research_discovery.time.sleep'):
            r=self.b.research_search('agent');self.assertTrue(r['ok'],r)
            self.assertIn('arxiv.org/api/query',fetch.call_args.args[0])
        with patch('harness.research_discovery.fetch_metadata',side_effect=OSError('offline')),patch('harness.research_discovery.time.sleep'):
            cached=self.b.research_search('agent');self.assertTrue(cached['cached']);self.assertIn('非最新',cached['note'])
            self.assertFalse(self.b.research_search('different query')['ok'])

    def test_weekly_popularity_cache_and_stale_fallback(self):
        rows=[{'paper':{'id':'2601.00001','title':'Low','summary':'Agent research','upvotes':1}},
              {'paper':{'id':'2601.00002','title':'High','summary':'Agent code','upvotes':42}}]
        from datetime import datetime
        for row in rows:row['paper']['submittedOnDailyAt']=datetime.now().isoformat()
        rows.append({'paper':{'id':'2601.00003','title':'Old popular','upvotes':9999,'submittedOnDailyAt':'2020-01-01'}})
        with patch('harness.research_discovery.fetch_metadata',return_value=json.dumps(rows).encode()) as fetch:
            result=self.b.research_weekly();self.assertEqual(result['items'][0]['title'],'High');self.assertEqual(len(result['items']),2)
            self.assertIn('week=',fetch.call_args.args[0]);self.assertTrue(self.b.research_weekly()['cached']);self.assertEqual(fetch.call_count,1)
        with patch('harness.research_discovery.fetch_metadata',side_effect=OSError('offline')):
            result=self.b.research_weekly(True);self.assertTrue(result['stale']);self.assertIn('旧缓存',result['warning'])
        self.assertTrue(self.b.research_click('2601.00002')['ok'])
        self.b.research_recommend();self.assertIn('2601.00002',self.b._research_search_cache)

    def test_metadata_retries_and_keeps_https_bounds(self):
        from harness.research_network import fetch_metadata
        from urllib.error import URLError
        from io import BytesIO
        from unittest.mock import Mock
        opener=Mock();opener.open.side_effect=[URLError('SSL EOF'),BytesIO(b'fixture')]
        with patch('harness.research_network.time.sleep'):
            self.assertEqual(fetch_metadata('https://export.arxiv.org/api/query',opener),b'fixture')
        self.assertEqual(opener.open.call_count,2)
        with self.assertRaises(ValueError):fetch_metadata('http://export.arxiv.org/api/query',opener)
        opener.open.side_effect=None;opener.open.return_value=BytesIO(b'oversize')
        with self.assertRaises(ValueError):fetch_metadata('https://arxiv.org/api/query',opener,limit=2)

    def test_recommendations_use_content_code_and_feedback(self):
        def item(ident,title,abstract):
            return {'id':ident,'title':title,'abstract':abstract,'authors':['Test'],'published':'2026-12-01',
                    'url':'https://arxiv.org/abs/'+ident,'pdf_url':'https://arxiv.org/pdf/'+ident}
        items=[item('2601.00001v1','GraphWidget comprehension','GraphWidget studies document comprehension on Dataset A.'),
               item('2601.00002v1','GraphWidget comprehension','GraphWidget studies document comprehension on Dataset A. https://github.com/test/graph-widget'),
               item('2601.00003v1','Stellar plasma','Observations of solar plasma and stellar oscillation.')]
        self.b.store.write('research_candidates',{'query':'GraphWidget','items':items})
        ranked=self.b.research_recommend();self.assertTrue(ranked['ok'],ranked)
        self.assertEqual(ranked['items'][0]['id'],items[1]['id'])
        first=ranked['items'][0];self.assertTrue(first['related_papers']);self.assertIn('GraphWidget',first['content_excerpt'])
        self.assertEqual(first['code_urls'],['https://github.com/test/graph-widget'])
        self.assertEqual(self.b.research_recommend(False)['items'][0]['id'],items[0]['id'])
        old=next(i['recommendation_score'] for i in ranked['items'] if i['id']==items[0]['id'])
        self.assertTrue(self.b.research_click(items[0]['id'])['ok'])
        clicked=next(i for i in self.b.research_recommend()['items'] if i['id']==items[0]['id'])
        self.assertGreater(clicked['recommendation_score'],old)
        self.b.research_feedback(items[1]['id'],-1)
        self.assertNotEqual(self.b.research_recommend()['items'][0]['id'],items[1]['id'])
        self.assertFalse(self.b.research_click('2601.99999')['ok'])
        self.assertFalse(self.b.research_feedback(items[0]['id'],True)['ok'])
        from assistant_web import Bridge
        from harness.desktop import DesktopStore
        restarted=Bridge(DesktopStore(self.b.store.root));self.addCleanup(restarted._shutdown)
        result=restarted.research_recommend()
        self.assertEqual(next(i['clicks'] for i in result['items'] if i['id']==items[0]['id']),1)
        self.assertEqual(next(i['feedback'] for i in result['items'] if i['id']==items[1]['id']),-1)

    def test_github_links_and_cross_paper_preference(self):
        from harness.research_recommendation import github_links,rank_candidates
        self.assertEqual(github_links('https://github.com/u/repo). https://github.com.evil/u/repo https://github.com/u/repo/tree/main'),['https://github.com/u/repo'])
        items=[{'id':'2601.00001v2','title':'Graph networks','abstract':'Graph networks classification.'},
               {'id':'2601.00002','title':'Graph networks','abstract':'Graph networks classification.'}]
        engagement={'2601.99999':{'title':'Graph networks','abstract':'Graph networks classification.','clicks':0}}
        baseline=rank_candidates(items,[],'',{},{} )[0]['recommendation_score']
        positive=rank_candidates(items,[],'',{'2601.99999':1},engagement)[0]['recommendation_score']
        self.assertGreater(positive,baseline)
        result=rank_candidates(items,[],'',{'2601.00001':-1},engagement)
        self.assertEqual(result[-1]['id'],'2601.00001v2')

    def test_retention_expiry_keep_and_source_boundaries(self):
        old=time.time_ns()-31*86400*10**9
        def saved(**extra):
            r=self.b._research_save({'title':'Retention fixture','workflow':'summary','sections':[],'citations':[],'scope':[],**extra})
            r['updated']=old;self.b.store.write('research-reports/'+r['id'],r);return r
        expired=saved();kept=saved(keep=True);opened=saved();fresh=saved()
        fresh['updated']=time.time_ns();self.b.store.write('research-reports/'+fresh['id'],fresh)
        self.b.research_report_open(opened['id'])
        folder=self.b.store.root/'research-exports';folder.mkdir()
        cache=folder/(expired['id']+'-'+expired['revision']+'.pdf');cache.write_bytes(b'cache')
        image=self.b.store.root/'research-images'/(expired['id']+'.png');image.parent.mkdir();image.write_bytes(b'image')
        outside=self.root/'saved.pdf';outside.write_bytes(b'saved')
        self.b._research_jobs['test']={'status':'running'}
        self.assertTrue(self.b.research_cleanup()['deferred']);self.assertTrue(cache.exists())
        self.b._research_jobs.clear()
        result=self.b.research_cleanup();self.assertEqual(result['removed'],1,result)
        self.assertFalse(cache.exists());self.assertFalse(image.exists())
        self.assertTrue(outside.exists());self.assertTrue(self.file.exists());self.assertTrue(self.b._paper_record(self.ident))
        self.assertEqual({r['id'] for r in self.b.research_boot()['reports']},{kept['id'],opened['id'],fresh['id']})
        self.assertEqual(self.b.research_cleanup(False)['removed'],0)

    def test_retention_settings_and_keep_persist(self):
        report=self.run_report()
        kept=self.b.research_keep_report(report['id'],report['revision'],True)
        self.assertTrue(kept['ok']);self.assertTrue(self.b._research_report(report['id'])['keep'])
        self.assertFalse(self.b.research_keep_report(report['id'],report['revision'],False)['ok'])
        for value in (-1,True,31,'30'):self.assertFalse(self.b.research_retention_save(value)['ok'])
        self.assertTrue(self.b.research_retention_save(0)['ok'])
        r=kept['report'];r['keep']=False;r['updated']=time.time_ns()-365*86400*10**9
        self.b.store.write('research-reports/'+r['id'],r)
        self.assertEqual(self.b.research_cleanup()['removed'],0)
        from assistant_web import Bridge
        from harness.desktop import DesktopStore
        other=Bridge(DesktopStore(self.b.store.root));self.addCleanup(other._shutdown)
        self.assertEqual(other.research_boot()['retention']['days'],0)
        other.research_retention_save(30)
        other._shutdown()
        restarted=Bridge(DesktopStore(self.b.store.root));self.addCleanup(restarted._shutdown)
        self.assertFalse(restarted.research_report_open(r['id'])['ok'])

    def test_pipeline_combines_sources_and_auto_exports(self):
        with patch.object(self.b,'_paper_json',side_effect=lambda prompt:json.loads(model_answer(prompt))):
            started=self.b.research_pipeline('reading',[self.ident]);self.assertTrue(started['ok'],started)
            state=self.wait_research(started['job_id']);self.assertEqual(state['status'],'completed',state)
        report=self.b._research_report(state['result']['report_id'])
        self.assertEqual(len(report['stage_reports']),4)
        self.assertEqual(set(report['auto_exports']),{'pdf','docx'})
        self.assertTrue(all(Path(p).is_file() for p in report['auto_exports'].values()))
        refs={c['ref'] for c in report['citations']}
        for part in report['sections']:
            for paragraph in part['paragraphs']:self.assertTrue(set(paragraph['refs'])<=refs)
        self.assertFalse(self.b.research_pipeline_preview('review',[self.ident])['ok'])

    def test_pipeline_cancel_guards_paper_and_preserves_source(self):
        import threading
        entered=threading.Event();release=threading.Event()
        def model(prompt):entered.set();release.wait(5);return json.loads(model_answer(prompt))
        with patch.object(self.b,'_paper_json',side_effect=model):
            started=self.b.research_pipeline('reading',[self.ident]);self.assertTrue(entered.wait(5))
            self.assertFalse(self.b.paper_delete(self.ident,self.b._paper_record(self.ident)['revision'])['ok'])
            self.b.research_cancel(started['job_id']);release.set()
            self.assertEqual(self.wait_research(started['job_id'])['status'],'cancelled')
        self.assertTrue(self.file.exists());self.assertFalse(any(r['workflow']=='pipeline' for r in self.b.research_boot()['reports']))

    def test_pipeline_failure_is_not_completed(self):
        with patch.object(self.b,'_paper_json',side_effect=ValueError('invalid evidence')):
            result=self.b.research_pipeline('reading',[self.ident]);state=self.wait_research(result['job_id'])
            self.assertEqual(state['status'],'failed');self.assertIn('invalid evidence',state['error'])
    def wait_research(self,ident):
        end=time.monotonic()+10
        while time.monotonic()<end:
            job=self.b.research_job(ident)['job']
            if job['status'] not in ('running','cancelling'):return job
            time.sleep(.02)
        self.fail('research job timed out')

    def run_report(self,workflow='summary',ids=None,question='GraphWidget comprehension',language='中文'):
        with patch.object(self.b,'_paper_json',side_effect=lambda prompt:json.loads(model_answer(prompt))):
            result=self.b.research_run(workflow,ids or [self.ident],question,1,0,language)
            self.assertTrue(result['ok'],result);job=self.wait_research(result['job_id']);self.assertEqual(job['status'],'completed',job)
        return self.b._research_report(job['result']['report_id'])

    def test_summary_and_keyword_qa_preserve_evidence(self):
        report=self.run_report()
        self.assertTrue(report['citations']);self.assertEqual(report['citations'][0]['page'],1)
        qa=self.run_report('qa');self.assertIn('关键词召回',qa['scope'][0])
        sources,total=retrieve([self.b._paper_record(self.ident)],'Dataset A')
        self.assertEqual(sources[0]['page'],2);self.assertEqual(total,2)

    def test_compare_requires_two_papers_and_two_sources(self):
        self.assertFalse(self.b.research_preview('compare',[self.ident],'compare')['ok'])
        second=self.root/'other.pdf';create_pdf(second,' Another model.')
        ident=self.b.paper_import(str(second))['id']
        report=self.run_report('compare',[self.ident,ident])
        self.assertTrue(report['sections'][0]['table'])
        self.assertEqual(len({c['paper_id'] for c in report['citations']}),2)

    def test_translation_is_aligned_and_preserves_formulas(self):
        row=self.b._paper_record(self.ident);row['blocks'][0]['text']='Formula $a+b=c$ is retained. ```python\nprint(1)\n```'
        self.b._paper_save(row)
        report=self.run_report('translate',language='中英对照')
        table=report['sections'][0]['table'];self.assertEqual(table['columns'],['原文','译文'])
        self.assertIn('$a+b=c$',table['rows'][0]['cells'][1]);self.assertIn('print(1)',table['rows'][0]['cells'][1])

    def test_translation_keeps_boundary_formulas_short_blocks_and_original_spacing(self):
        row=self.b._paper_record(self.ident)
        raw='a'*993+' $$z=x² +  y$$\nEnd.'
        row['blocks'][0]['text']=raw
        row['blocks'][1]['text']='Ⅱ'
        self.b._paper_save(row)
        report=self.run_report('translate',language='中英对照')
        rows=[r['cells'] for s in report['sections'] for r in s['table']['rows']]
        self.assertEqual(''.join(c[0] for c in rows),raw+'Ⅱ')
        self.assertTrue(any('$$z=x² +  y$$' in c[1] for c in rows))
        self.assertFalse(any('PRESERVE_' in c[1] for c in rows))
        self.assertEqual(rows[-1][0],'Ⅱ')

    def test_translation_rejects_partially_valid_results(self):
        def reply(prompt):
            result=json.loads(model_answer(prompt))
            result['sections'][0]['paragraphs'][-1]['text']='a'*12001
            return result
        with patch.object(self.b,'_paper_json',side_effect=reply):
            job=self.wait_research(self.b.research_run('translate',[self.ident])['job_id'])
        self.assertEqual(job['status'],'failed',job)
        self.assertFalse(self.b.research_boot()['reports'])

    def test_false_quote_is_rejected(self):
        source={'paper_id':self.ident,'paper_title':'paper',**self.b._paper_record(self.ident)['blocks'][0]}
        payload={'title':'bad','sections':[{'heading':'bad','paragraphs':[{'text':'invented','evidence':[{'paper_id':self.ident,'block_id':source['id'],'quote':'nonexistent quote'}]}]}]}
        self.assertRaises(ValueError,validate_report,payload,[source])

    def test_translation_merged_paragraph_recovers_per_source(self):
        calls=[]
        def answer(prompt):
            calls.append(prompt)
            if len(calls)==1:return {'title':'译文','sections':[{'heading':'译文','paragraphs':[{'text':'模型合并了原文段落'}]}]}
            return json.loads(model_answer(prompt))
        with patch.object(self.b,'_paper_json',side_effect=answer):
            started=self.b.research_run('translate',[self.ident],'',1,0,'中英对照')
            job=self.wait_research(started['job_id']);self.assertEqual(job['status'],'completed',job)
        report=self.b._research_report(job['result']['report_id'])
        self.assertGreater(len(calls),1);self.assertEqual(len(report['citations']),2)
        self.assertEqual(sum(len(s['table']['rows']) for s in report['sections']),2)

    def test_native_pdf_word_export_and_edit_guard(self):
        from pypdf import PdfReader
        from docx import Document
        report=self.run_report()
        for fmt in ('pdf','docx'):
            result=self.b.research_export(report['id'],fmt);self.assertTrue(result['ok'],result)
            if fmt=='pdf':self.assertIn('原文证据',''.join(p.extract_text() for p in PdfReader(result['path']).pages))
            else:self.assertIn('原文证据',' '.join(p.text for p in Document(result['path']).paragraphs))
        self.assertFalse(self.b.research_edit(report['id'],'title','body','old-revision')['ok'])

    def test_csv_statistics_chart_and_export_without_model(self):
        csv=self.root/'metrics.csv';csv.write_text('epoch,accuracy,loss\n1,0.7,0.9\n2,0.9,0.4\n3,nan,0.2\n',encoding='utf-8')
        result=self.b.research_csv(str(csv));self.assertTrue(result['ok'],result)
        report=self.b._research_report(result['report_id']);self.assertEqual(report['sections'][0]['table']['rows'][0]['cells'][1],'2')
        self.assertTrue(self.b.research_image(report['id'])['url'].startswith('data:image/png'))
        self.assertTrue(self.b.research_export(report['id'],'pdf')['ok'])

    def test_batch_import_keeps_duplicates_and_reports_versions(self):
        with self.file.open('rb') as stream:data=stream.read()
        copy=self.root/'renamed.pdf';copy.write_bytes(data)
        job=self.wait_research(self.b.research_import([str(copy)])['job_id'])
        self.assertTrue(job['result']['imported'][0]['existing'])
        self.assertEqual(len(self.b.papers_list()['items']),1)

    def test_citation_graph_does_not_invent_missing_edges(self):
        first=self.b._paper_record(self.ident);second=json.loads(json.dumps(first));second.update(id='a'*32,title='second',metadata={'title':'A clear reference title'})
        self.assertEqual(citation_graph([first,second])['edges'],[])
        first['blocks'].append({'id':'ref','page':3,'text':'References\nA clear reference title. Author, 2024.'})
        graph=citation_graph([first,second]);self.assertEqual(len(graph['edges']),1)
        self.assertEqual(graph['edges'][0]['target'],second['id'])
        from harness.research_export import render_citation_graph
        from PIL import Image
        image=self.root/'citation-graph.png';render_citation_graph(graph,image)
        with Image.open(image) as rendered:self.assertEqual(rendered.size,(1200,850))

    def test_retired_skill_removed_and_user_history_preserved(self):
        from harness.skills import discover
        from harness.research_core import migrate_retired_skill_state
        self.assertNotIn('research-assistant',[s.name for s in discover()])
        old='【已预载技能】\n【技能：research-assistant】old instructions'
        state={'_extra_system':[old], 'messages':[{'role':'system','content':'base\n'+old},{'role':'user','content':'我想了解 research-assistant'}]}
        migrated=migrate_retired_skill_state(state)
        self.assertEqual(migrated['_extra_system'],[])
        self.assertNotIn('old instructions',migrated['messages'][0]['content'])
        self.assertEqual(migrated['messages'][1],state['messages'][1])
        self.assertIn('侧栏',self.b.preload_skill('research-assistant'))

    def test_arxiv_search_metadata_and_redirect_boundary(self):
        from harness.research_discovery import ArxivRedirect
        from urllib.request import Request
        from io import BytesIO
        xml=b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/abs/1706.03762v7</id><title>GraphWidget paper</title><summary>Document comprehension.</summary><published>2024-01-01</published><author><name>Fixture Author</name></author></entry></feed>'
        with patch('harness.research_discovery.build_opener') as opener:
            opener.return_value.open.return_value=BytesIO(xml)
            result=self.b.research_search('GraphWidget')
        self.assertTrue(result['ok'],result);self.assertEqual(result['items'][0]['id'],'1706.03762v7')
        self.assertTrue(result['items'][0]['pdf_url'].startswith('https://arxiv.org/pdf/'))
        self.assertRaises(ValueError,ArxivRedirect().redirect_request,Request('https://arxiv.org/pdf/1706.03762'),None,302,'',{},'http://127.0.0.1/private')


if __name__=='__main__':
    suite=unittest.TestSuite(ResearchCheck(name) for name in ResearchCheck.__dict__ if name.startswith('test_'))
    suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(ResearchChunkLimitCheck))
    result=unittest.TextTestRunner(verbosity=2).run(suite);sys.exit(not result.wasSuccessful())
