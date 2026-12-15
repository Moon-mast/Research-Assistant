"""Offline retrieval metrics; optional argument is the read-only contest PDF folder."""
from io import BytesIO
import json
from pathlib import Path
import sys
import threading
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'examples')]
sys.path.append(str(ROOT / '.venv/Lib/site-packages'))
from harness.research_core import retrieve, validate_report, prompt_sources
from harness.research_retrieval import RetrievalCache, hybrid_evidence
from research_quality_check import paper

SAMPLES=None


class RetrievalTests(unittest.TestCase):
    def setUp(self):
        self.cache=RetrievalCache()
        self.p=paper('Study', 'Title\nAbstract\nA brief method.',
                     'The named algorithm is FieldLens. Large fields change over time.',
                     'A randomized trial measured latency at 25 ms on 40 devices.',
                     'The method has a batch size of 16 with dropout.',
                     'Training took 200 steps on the compact model with regularization.',
                     'Data augmentation is a separate experiment.',
                     'We publish a protocol for measurements of biological surveys.',
                     'References\nCitation about FieldLens latency batch size. '*20)

    def search(self,papers,query,first=1,last=0,**kwargs):
        return hybrid_evidence(papers,query,first,last,limit=1700,compare=len(papers)>1,
                               cache=self.cache,**kwargs)

    def test_exact_vector_rrf_and_local_glossary(self):
        for question,page in [('FieldLens',2),('延迟是多少？',3),('batch size',4),('regularized',5)]:
            *_,trace=self.search([self.p],question)
            hit=trace['hits'][0]
            self.assertEqual(hit['page'],page,hit)
            self.assertGreater(hit['vector'],0)
            self.assertGreater(hit['rrf'],0)
            self.assertTrue(all(h['page']<8 for h in trace['hits']))
        self.assertEqual(trace['index_hits'],1)
        self.assertEqual(trace['latent_indexes'],1)
        self.assertEqual(hit['bm25'],0)  # subword retrieval found a morphological variant
        *_,trace=self.search([self.p],'视野镜',terms=[{'en':'FieldLens','zh':'视野镜'}])
        self.assertEqual(trace['hits'][0]['page'],2)
        self.p['blocks'][1]['text']='Updated document excerpt.'
        self.assertFalse(self.search([self.p],'FieldLens')[-1]['index_hits'])

    def test_scope_budget_and_unsupported_window(self):
        papers=[{**self.p,'id':str(n)} for n in range(3)]
        sources,batches,_,_,_=self.search(papers,'latency',2,4)
        self.assertTrue(all(2<=s['page']<=4 for s in sources))
        for batch in batches:
            self.assertLessEqual(len(json.dumps(batch,ensure_ascii=False).encode()),1700)
            self.assertGreaterEqual(len({r['paper_id'] for r in batch}),2)
        source=sources[0]
        payload={'sections':[{'paragraphs':[{'text':'fact','evidence':[{'paper_id':source['paper_id'],
            'block_id':source['id'],'quote':source['text']}]}]}]}
        with self.assertRaisesRegex(ValueError,'原文|证据'):
            validate_report(payload,sources,provided=[{**source,'text':'Only this window was shown.'}])
        with self.assertRaisesRegex(ValueError,'证据不足'):
            self.search([self.p],'latency',8,8)

    def test_preview_and_budgeted_team_packet_keep_late_match(self):
        from harness.research_agents import _evidence
        paragraph='A sentence with no result. '*23+'On this board the GPU P100 took 45 ms to run.'
        record=paper('study',paragraph)
        *_,trace=self.search([record],'GPU P100')
        hit=trace['hits'][0]
        self.assertIn('GPU P100',hit['quote'])
        self.assertIn(hit['quote'],paragraph)
        self.assertLessEqual(len(hit['quote']),300)
        packet=_evidence([record],[hit],190)[0][0]
        self.assertIn('GPU P100',packet['text'])
        self.assertIn(packet['text'],hit['quote'])
        self.assertLessEqual(len(json.dumps([packet],ensure_ascii=False,separators=(',',':')).encode()),190)

    def test_acronym_plural_wins_over_generic_training_aliases(self):
        study=paper('Hardware review','First section.','Training optimizer learning rate. '*8,
                    'Small studies used a group of six modern GPUs. '+('other details. '*32))
        *_,trace=self.search([study],'训练使用了什么 GPU？')
        self.assertEqual(trace['hits'][0]['page'],3)
        self.assertIn('GPUs',trace['hits'][0]['quote'])
        self.assertGreater(trace['hits'][0]['bm25'],0)

    def test_compare_paragraph_needs_two_distinct_quoted_papers(self):
        sources=[{'paper_id':str(i),'paper_title':'Report','id':'b1','page':1,'text':f'Study {i} uses the protocol.'}
                 for i in (1,2)]
        evidence=[{'paper_id':r['paper_id'],'block_id':r['id'],'quote':r['text']} for r in sources]
        para={'text':'Both use the protocol.','evidence':evidence}
        payload={'sections':[{'paragraphs':[para]}]}
        self.assertEqual(len(validate_report(payload,sources,compare=True)['citations']),2)
        for bad in (evidence[:1],evidence[:1]*2,[evidence[0],dict(evidence[1],quote='Not from this paper')]):
            para['evidence']=bad
            with self.assertRaisesRegex(ValueError,'证据'):
                validate_report(payload,sources,compare=True)

    def test_short_labels_do_not_expose_hash_or_cross_passage_boundaries(self):
        original={'paper_id':'5'*32,'paper_title':'Private filename','id':'p1b1','page':1,
                  'text':'First passage. Second passage.'}
        rows=[dict(original,text=t) for t in ('First passage.','Second passage.')]
        public=prompt_sources(rows)
        self.assertNotIn(original['paper_id'],str(public))
        self.assertNotIn('Private filename',str(public))
        evidence={'paper_id':'P1','block_id':'B2','quote':'Second passage.'}
        payload={'sections':[{'paragraphs':[{'text':'Reported finding.','evidence':[evidence]}]}]}
        def check():
            return validate_report(payload,[original],provided=rows,short_ids=True)
        citation=check()['citations'][0]
        self.assertEqual(citation['paper_id'],original['paper_id'])
        self.assertEqual(citation['block_id'],original['id'])
        for wrong in ('B1','B3',original['id']):
            evidence['block_id']=wrong
            with self.assertRaisesRegex(ValueError,'证据'):
                check()

    def test_cancel_timeout_and_no_remote(self):
        job={'cancel':threading.Event()};job['cancel'].set()
        with self.assertRaisesRegex(ValueError,'取消'):
            self.search([self.p],'latency',job=job)
        with self.assertRaisesRegex(ValueError,'超时'):
            self.search([self.p],'latency',timeout=0)
        self.assertFalse(self.cache.entries)

    def test_official_hit_rate(self):
        if not SAMPLES:self.skipTest('pass the contest sample folder')
        from pypdf import PdfReader
        record=paper('sample',*(p.extract_text() for p in PdfReader(BytesIO((SAMPLES/'1706.03762v1.pdf').read_bytes())).pages))
        questions=[('training hardware GPU','P100'),('optimizer Adam beta','0.98'),('English German BLEU score','28.4'),
                   ('multi-head attention','multi-head'),('position encoding','positional encoding'),
                   ('label smoothing regularization','label smoothing'),('learning rate schedule','warmup')]
        baseline=hybrid=old_bytes=new_bytes=0
        for query,marker in questions:
            rows,_=retrieve([record],query,limit=4)
            old=any(marker.casefold() in r['text'].casefold() for r in rows)
            _,batches,_,_,trace=self.search([record],query)
            new=any(marker.casefold() in r['text'].casefold() for b in batches for r in b)
            old_bytes+=sum(len(r['text'].encode()) for r in rows)
            new_bytes+=sum(len(r['text'].encode()) for group in batches for r in group)
            baseline+=old
            hybrid+=new
            print(query,old,new,[hit['page'] for hit in trace['hits']])
        print('Target text in top 4, lexical blocks / hybrid passages:',baseline,hybrid,'of',len(questions))
        print('Raw text bytes returned, lexical / hybrid:',old_bytes,new_bytes)
        self.assertGreaterEqual(hybrid,5)


if __name__=='__main__':
    if len(sys.argv)>1 and not sys.argv[1].startswith('-'):
        SAMPLES=Path(sys.argv.pop(1))
    unittest.main(verbosity=2)
