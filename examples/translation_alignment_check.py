import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from harness.research_translation import align_translation

def payload(*paragraphs):return {'sections':[{'paragraphs':list(paragraphs)}]}
class AlignmentCheck(unittest.TestCase):
    def setUp(self):self.rows=[{'translation_id':'T1','text':'first'},{'translation_id':'T2','text':'second'}]
    def test_split_and_reordered_ids_align_to_source(self):
        out=align_translation(payload({'text':'乙','translation_id':'T2'},{'text':'甲一','translation_id':'T1'},{'text':'甲二','translation_id':'T1'}),self.rows)
        self.assertEqual([p['text'] for p in out],['甲一\n\n甲二','乙'])
    def test_merged_without_ids_requires_individual_recovery(self):
        self.assertIsNone(align_translation(payload({'text':'合并译文'}),self.rows))
    def test_single_original_can_have_multiple_translation_paragraphs(self):
        out=align_translation(payload({'text':'甲'},{'text':'乙'}),self.rows[:1]);self.assertEqual(out[0]['text'],'甲\n\n乙')
    def test_empty_and_unknown_ids_rejected(self):
        self.assertIsNone(align_translation(payload({'text':' '}),self.rows[:1]))
        self.assertIsNone(align_translation(payload({'text':'甲','translation_id':'T3'}),self.rows[:1]))
    def test_formula_tokens_cannot_be_missing_duplicated_or_foreign(self):
        rows=[{'translation_id':'T1','text':'PRESERVE_0001'}]
        for text in ['公式没了','PRESERVE_0001 PRESERVE_0001','PRESERVE_0001 PRESERVE_0002']:
            self.assertIsNone(align_translation(payload({'text':text}),rows))
    def test_repair_rechecks_cached_row_before_binding_it_to_source(self):
        from harness.research_translation import translate_report_batch
        from harness import research_checkpoint as cp
        from types import SimpleNamespace
        from unittest.mock import Mock
        import json, threading
        cache = {}
        store = SimpleNamespace(read=cache.get, write=cache.__setitem__)
        job = {'_checkpoint': SimpleNamespace(store=store, path='fixture', signature='test'),
               'cancel':threading.Event(), 'cache_hits':0}
        rows = [dict(r, page=1, id=str(i)) for i,r in enumerate(self.rows)]
        rows[0]['text'] += ' PRESERVE_0001'
        prompt = 'fixture\n资料：' + json.dumps(rows)
        owner = Mock()
        owner._research_call.side_effect = [payload({'text':'merged'}), payload({'text':'甲 PRESERVE_0001'}), TimeoutError()]
        with self.assertRaises(TimeoutError):
            translate_report_batch(owner,job,prompt,rows,1,1)
        single = owner._research_call.call_args_list[1].args[0]
        interrupted = cache.copy()
        for invalid in ([], [{'text':'甲'}], [{'text':'甲 PRESERVE_0002'}], [{'text':'甲 PRESERVE_0001'}, {'text':'乙'}]):
            cache.clear()
            cache.update(interrupted)
            cp.save_part(job,'translation-single',single,invalid)
            job['cache_hits'] = 0
            owner._research_call.reset_mock()
            owner._research_call.side_effect = [payload({'text':'甲 PRESERVE_0001'}),payload({'text':'乙'})]
            _, result = translate_report_batch(owner,job,prompt,rows,1,1)
            self.assertEqual([p['text'] for p in result],['甲 PRESERVE_0001','乙'])
            self.assertEqual(owner._research_call.call_args_list[0].args[0],single)
            self.assertEqual(owner._research_call.call_count,2)
            self.assertEqual(job['cache_hits'],1)

    def test_report_split_preserves_boundaries_in_both_languages(self):
        from harness.research_translation import translation_splitter
        terms=[{'en':'attention mechanism','zh':'注意力机制'}]
        for language,span in [('中文','attention mechanism'),('English','注意力机制'),('中文','$$a+b=c$$'),
                              ('中文','`x = 42`'),('中文','```python\n    x = 42\n```'),('中文','[1,\n 2]')]:
            text='A'*995+' '+span+' followed by more ordinary text.'
            for report in (False,True):
                pieces=list(translation_splitter(terms,language,report=report)(text))
                self.assertEqual(''.join(pieces),text)
                self.assertEqual(sum(span in part for part in pieces),1)
        split=translation_splitter([], '中文',report=True)
        self.assertEqual(list(split('a'*1001)),['a'*1001])
        with self.assertRaisesRegex(ValueError,'1200'):
            list(split('$$'+'x'*1300+'$$'))

    def test_identical_count_legacy_output_stays_supported(self):
        self.assertEqual(len(align_translation(payload({'text':'甲'},{'text':'乙'}),self.rows)),2)
if __name__=='__main__':unittest.main(verbosity=2)
