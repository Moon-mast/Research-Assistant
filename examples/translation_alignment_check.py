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
    def test_identical_count_legacy_output_stays_supported(self):
        self.assertEqual(len(align_translation(payload({'text':'甲'},{'text':'乙'}),self.rows)),2)
if __name__=='__main__':unittest.main(verbosity=2)
