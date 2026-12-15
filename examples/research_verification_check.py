"""Conservative local checks for numeric and factual consistency."""
import copy
import threading
import unittest
from unittest.mock import patch
from paper_reading_check import ReadingCase
from harness.research_verification import audit_report, check_claim, check_translation, verification_lines


class VerificationTests(ReadingCase):
    def test_claim_workflow_vetoes_wrong_value_and_rejects_invented_quotes(self):
        self.record['blocks']=[{'page':1,'id':'p1b1','text':'FieldLens accuracy was 92.4% on Dataset Z.'}]
        self.b._paper_save(self.record)
        def run(claim):
            job=self.wait(self.b.research_run('claim',[self.ident],claim),research=True)
            return self.b._research_report(job['result']['report_id'])
        with patch.object(self.b,'_paper_json',side_effect=self.answer):
            self.assertEqual(run('FieldLens accuracy 92.4%')['claim_review']['conclusion'],'引句支持')
            veto=run('FieldLens accuracy 99.9%')
            self.assertEqual(veto['claim_review']['conclusion'],'证据不足')
            self.assertTrue(any('99.9%' in s and '降为' in s for s in veto['scope']))
            self.assertTrue(all(self.ident not in prompt for prompt in self.calls))
        with patch.object(self.b,'_paper_json',return_value={'verdict':'conflict','reason':'同条件结果不同。','evidence':[
                {'paper_id':'P1','block_id':'B1','quote':'FieldLens accuracy was 92.4% on Dataset Z.'}]}):
            self.assertEqual(run('FieldLens accuracy 88.1%')['claim_review']['conclusion'],'存在相反证据')
        with patch.object(self.b,'_paper_json',return_value={'verdict':'supported','reason':'不应被保存','evidence':[]}):
            self.wait(self.b.research_run('claim',[self.ident],'FieldLens accuracy'),research=True,status='failed')
        with patch.object(self.b,'_paper_json',return_value={'verdict':'uncertain','reason':'unknown','evidence':[]}):
            uncertain=run('FieldLens loss')
            self.assertEqual(uncertain['claim_review']['conclusion'],'证据不足')
            self.assertFalse(uncertain['sections'])

    def test_units_numbers_polarity_and_ids(self):
        cases=[
            ('Latency 100 ms',['Latency is 0.1 seconds'],False),
            ('吞吐量达到 1,000.0',['Throughput equals 1e3'],False),
            ('A drop of −2.5%',['A drop of -2.5 percent.'],False),
            ('准确率为百分之九十，提升 2 个百分点',['Accuracy rose 2%.'],True),
            ('准确率为90%',['accuracy was 0.9'],True),
            ('精确率为 95%',['Recall = 95% and precision = 80%.'],True),
            ('X 导致 Y',['X is correlated with Y.'],True),
            ('结果显著提高',['The effect was not significant.'],True),
            ('This is the first ever result',['A test.'],True),
            ('doi:10.1111/abc-2',['doi:10.1111/abc-3'],True),
            ('arXiv:2301.01234v2',['arXiv:2301.01234v1'],True),
            ('准确率在数据集 B 上为 95%',['Accuracy on Dataset A is 95%.'],True),
            ('准确率在数据集 A 上为 95%',['Accuracy on Dataset A is 95%.'],False),
            ('延迟上升了 5 毫秒',['Latency decreased by 5 ms.'],True),
            ('延迟下降了 5 毫秒',['Latency decreased by 5 ms.'],False),
            ('p > 0.05',['We found p < 0.05.'],True),
            ('p值≤0.05',['An effect with p-value <= .050.'],False),
            ('模型性能 [S1]',['Experiment results'],False)]
        for text,quotes,warn in cases:
            with self.subTest(text=text):
                self.assertEqual(bool(check_claim(text,quotes)),warn,check_claim(text,quotes))

    def test_translation_checks_the_reverse_direction_and_count(self):
        self.assertFalse(check_claim('Latency was measured',['Latency was measured at 20 ms.']))
        self.assertTrue(check_translation('测量了延迟。','Latency was measured at 20 ms.'))
        self.assertFalse(check_translation('延迟 20 毫秒。','Latency 0.02 seconds.'))
        self.assertTrue(check_translation('延迟 20 毫秒。','The two delays were 20 ms and 20 ms.'))
        self.assertTrue(check_translation('0.05','p < .05'))
        report={'workflow':'translate','citations':[{'ref':'A','quote':'Latency 5 ms.'}],
                'sections':[{'paragraphs':[{'text':'测量了延迟','refs':['A']}]}]}
        self.assertEqual(audit_report(report)['flagged'],1)

    def test_per_statement_scope_and_computed_rows(self):
        report={'citations':[{'ref':'A','quote':'accuracy 90%'},{'ref':'B','quote':'accuracy 80%'}],
            'sections':[{'paragraphs':[{'text':'accuracy 80%','refs':['A']},{'text':'90%','proposal':True,'refs':[]}],
                         'table':{'columns':['原文','译文'],'rows':[{'cells':['90%','81%'],'refs':['B']}]}},
                        {'paragraphs':[], 'table':{'computed':True,'rows':[{'cells':['120%'],'refs':[]}]}}]}
        result=audit_report(report)
        self.assertEqual((result['claims'],result['numbers'],result['flagged']),(2,2,2))
        self.assertIn('80%',result['findings'][0]['issues'][0])
        self.assertIn('81%',result['findings'][1]['issues'][0])
        self.assertEqual(len(verification_lines({'verification':result})),3)
        ev=threading.Event();ev.set()
        with self.assertRaisesRegex(ValueError,'取消'):
            audit_report(report,job={'cancel':ev})
        with self.assertRaisesRegex(ValueError,'超时'):
            audit_report(report,timeout=0)

    def test_real_report_recheck_and_source_removed(self):
        self.record['blocks'][0]['text']='The experiment had accuracy 82.5% on the test set.'
        self.b._paper_save(self.record)
        def fixture(prompt):
            result=self.answer(prompt)
            result['answer']='Accuracy 98.5% on the test set.'
            return result
        with patch.object(self.b,'_paper_json',side_effect=fixture):
            job=self.wait(self.b.research_run('qa',[self.ident],'accuracy'),research=True)
        ident=job['result']['report_id']
        report=self.b._research_report(ident)
        self.assertTrue(report['verification']['flagged'])
        before=copy.deepcopy(report)
        def audit():
            return self.wait(self.b.research_verify(ident,report['revision']),research=True)['result']['verification']
        with patch.object(self.b,'_paper_json',side_effect=AssertionError('no remote calls')):
            self.assertGreater(audit()['reviewed'],0)
            self.assertFalse(self.b.research_verify(ident,'stale')['ok'])
            self.assertTrue(self.b.paper_delete(self.ident,self.record['revision'])['ok'])
            self.assertEqual(audit()['reviewed'],0)
        self.assertEqual(before,self.b._research_report(ident))
        self.assertTrue(self.b.research_export(ident,'pdf')['ok'])
        self.assertTrue(self.b.research_export(ident,'docx')['ok'])


if __name__=='__main__':
    unittest.main()
