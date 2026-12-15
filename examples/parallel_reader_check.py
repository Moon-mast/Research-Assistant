"""Persistence, segmentation, privacy, cache integrity and explicit page resume."""
from dataclasses import replace
import json
import unittest
from unittest.mock import patch
from paper_reading_check import ReadingCase
from harness.research_translation import protect_translation, restore_translation, reading_segments


class ParallelTests(ReadingCase):
    def preview(self, language='中文'):
        data=self.b.paper_parallel(self.ident,self.record['revision'],1,language)
        self.assertTrue(data['ok'],data)
        return data

    def parallel(self, p):
        return self.b.paper_read(self.ident,p['anchor'],'parallel',p['language'],'','',p['connection'],p['glossary'])

    def test_checked_page_reuse_and_invalidation(self):
        with patch.object(self.b,'_paper_json',side_effect=self.answer):
            p=self.preview()
            self.assertFalse(self.calls)
            self.assertFalse(self.parallel({**p,'anchor':{**p['anchor'],'page':2}})['ok'])
            self.wait(self.parallel(p))
            self.assertEqual(self.preview()['requests'],0)
            job=self.wait(self.parallel(p))
            self.assertEqual(job['model_requests'],0)
            self.assertGreater(job['cache_hits'],0)
            self.assertEqual(len(self.calls),1)
            self.assertGreater(self.preview('English')['requests'],0)
            self.assertNotIn('private',self.calls[0])
            self.wait(self.submit())
            self.assertEqual(self.wait(self.submit())['model_requests'],0)
            self.assertEqual(len(self.calls),2)
        self.restart()
        self.assertEqual(self.preview()['requests'],0)
        self.b.config=replace(self.cfg,model='changed')
        self.assertGreater(self.preview()['requests'],0)
        self.b.config=replace(self.cfg,base_url='http://127.0.0.1:2/v1')
        self.assertGreater(self.preview()['requests'],0)
        self.b.config=self.cfg
        self.record['revision']='updated'
        self.b._paper_save(self.record)
        self.assertGreater(self.preview()['requests'],0)

    def test_terms_are_bidirectional_precise_and_versioned(self):
        pairs=[{'en':'Attention','zh':'注意力'},{'en':'Attention layers','zh':'注意力层'}]
        for original,lang,expected in [('ATTENTION layers attention attentional $attention$','中文','注意力层 注意力 attentional $attention$'),
                                       ('注意力层与注意力','English','Attention layers与Attention')]:
            rows=[{'text':original}]
            protected=protect_translation(rows,pairs,lang)
            self.assertEqual(restore_translation(rows[0]['text'],protected),expected)
        old=self.preview()
        version=self.b.paper_glossary()['revision']
        self.assertFalse(self.b.paper_glossary(pairs+pairs,version)['ok'])
        self.assertTrue(self.b.paper_glossary(pairs,version)['ok'])
        self.assertFalse(self.b.paper_glossary([],version)['ok'])
        self.assertFalse(self.parallel(old)['ok'])
        with patch.object(self.b,'_paper_json',side_effect=self.answer):
            self.wait(self.parallel(self.preview()))
        self.assertIn('注意力',self.preview()['parts'][0]['answer'])
        self.assertNotIn('attention',self.calls[0])
        self.assertNotIn('注意力层',self.calls[0])
        self.restart()
        self.assertEqual(self.b.paper_glossary()['terms'],pairs)
        self.assertEqual(self.preview()['requests'],0)
        self.assertTrue(self.b.paper_glossary([],self.b.paper_glossary()['revision'])['ok'])
        self.assertGreater(self.preview()['requests'],0)

    def test_page_resume_charges_only_missing_rows(self):
        self.record['blocks']=[{'id':'p1b1','page':1,'text':''.join(f'Paragraph {i}. Study observations.\n' for i in range(30))}]
        self.b._paper_save(self.record)
        p=self.preview()
        self.assertEqual(p['requests'],3)
        def fail_second(prompt):
            if len(self.calls)==1:
                raise RuntimeError('test interruption')
            return self.answer(prompt)
        with patch.object(self.b,'_paper_json',side_effect=fail_second):
            job=self.wait(self.parallel(p),status='failed')
        self.assertEqual(job['model_requests'],2)
        self.restart()
        self.assertEqual(self.preview()['requests'],2)
        item=self.b.paper_open(self.ident)['reader']['checkpoints'][0]
        self.assertEqual(item['done'],12)
        with patch.object(self.b,'_paper_json',side_effect=self.answer):
            job=self.wait(self.b.research_resume(item['id']))
        self.assertEqual(job['model_requests'],4)
        self.assertEqual(job['cache_hits'],12)
        self.assertFalse(self.b.paper_open(self.ident)['reader']['checkpoints'])
        self.assertNotIn('Paragraph 0.',self.calls[-2])
        self.assertEqual(self.preview()['requests'],0)

    def test_lossless_long_formula_and_literals(self):
        raw='prefix '*130+'$$x = \n'+('y '*600)+'$$\n第二段🚀\nPRESERVE_0001'
        pieces=list(reading_segments(raw))
        self.assertEqual(''.join(pieces),raw)
        self.assertTrue(any(p.count('$$')==2 for p in pieces))
        rows=[{'text':x} for x in pieces]
        lookup=protect_translation(rows)
        self.assertEqual(''.join(restore_translation(p['text'],lookup) for p in rows),raw)

    def test_cache_tampering_rejected(self):
        with patch.object(self.b,'_paper_json',side_effect=self.answer):
            self.wait(self.parallel(self.preview()))
        name='paper-reading/'+self.ident
        state=self.b.store.read(name,None)
        state['translations'][0]['answer']='fabricated'
        self.b.store.write(name,state)
        self.assertFalse(self.b.paper_parallel(self.ident,self.record['revision'],1,'中文')['ok'])
        self.assertTrue(self.b.paper_clear_reading(self.ident,self.record['revision'])['ok'])
        self.assertGreater(self.preview()['requests'],0)

    def test_stale_or_changed_quantities_are_flagged_on_cached_page(self):
        self.record['blocks']=[{'id':'p1b1','page':1,'text':'The latency was 15 ms.'}]
        self.b._paper_save(self.record)
        wrong={'translations':[{'translation_id':'T1','text':'延迟为 50 毫秒。'}]}
        with patch.object(self.b,'_paper_json',return_value=wrong):
            self.wait(self.parallel(self.preview()))
        self.restart()
        with patch.object(self.b,'_paper_json',side_effect=AssertionError('No automatic retry on a warning')):
            data=self.preview()
            self.assertEqual(data['requests'],0)
            self.assertIn('50',str(data['parts'][0]['issues']))
            self.assertIn('15',str(data['parts'][0]['issues']))


if __name__=='__main__':
    unittest.main()
