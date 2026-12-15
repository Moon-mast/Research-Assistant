"""Per-page local extraction tests. Optional argument: read-only competition samples."""
import hashlib
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'examples')]
sys.path.append(str(ROOT/'.venv/Lib/site-packages'))
from paper_reading_check import ReadingCase
from paper_fixture import create_layout_pdf
from harness.paper_layout import inspect_page, extract_layout

SAMPLES=None


class LayoutTests(ReadingCase):
    def setUp(self):
        super().setUp()
        self.path=self.root/'test-layout.pdf'
        create_layout_pdf(self.path)
        self.pid=self.b.paper_import(str(self.path))['id']
        self.rev=self.b._paper_record(self.pid)['revision']

    def test_layout_cache_and_delete_only_managed_copy(self):
        before=self.b._paper_record(self.pid)
        original=self.path.read_bytes()
        self.assertFalse(self.b.paper_layout(self.pid,'stale',1)['ok'])
        self.assertFalse(self.b.paper_layout(self.pid,self.rev,True)['ok'])
        data=self.wait(self.b.paper_layout(self.pid,self.rev,1))['result']
        self.assertEqual(data['columns'],2)
        items={r['kind']:r for r in data['regions']}
        self.assertIn('E = m',items['formula']['text'])
        self.assertIn('learning curve',items['image']['caption'])
        self.assertIn(['FieldLens','91.5%'],items['table']['cells'])
        self.assertTrue(data['preview'].startswith('data:image/jpeg;base64,'))
        for r in data['regions']:
            x,y,right,bottom=r['bbox']
            self.assertTrue(0<=x<right<=data['width'] and 0<=y<bottom<=data['height'])
        self.restart()
        with patch('harness.paper_layout.inspect_page',side_effect=AssertionError('cached page')):
            self.assertEqual(self.wait(self.b.paper_layout(self.pid,self.rev,1))['cache_hits'],1)
        self.assertEqual(before,self.b._paper_record(self.pid))
        self.assertTrue(self.b.paper_delete(self.pid,self.rev)['ok'])
        self.assertFalse((self.b.store.root/'paper-layout'/(self.pid+'.json')).exists())
        self.assertEqual(self.path.read_bytes(),original)

    def test_cancel_timeout_tamper(self):
        cancel=threading.Event()
        cancel.set()
        digest=hashlib.sha256(self.path.read_bytes()).hexdigest()
        with self.assertRaisesRegex(ValueError,'取消'):
            inspect_page(self.path,digest,1,cancel)
        cancel.clear()
        with self.assertRaisesRegex(ValueError,'超时'):
            inspect_page(self.path,digest,1,cancel,timeout=0)
        managed=self.b.store.root/'paper-files'/(self.pid+'.pdf')
        managed.write_bytes(b'invalid local test copy')
        failed=self.wait(self.b.paper_layout(self.pid,self.rev,1),status='failed')
        self.assertIn('变化',failed['error'])

    def test_official_page_objects(self):
        if not SAMPLES:self.skipTest('pass the contest PDF folder')
        paper=(SAMPLES/'1706.03762v1.pdf').read_bytes()
        page=extract_layout(paper,3)
        formulas=[r for r in page['regions'] if r['kind']=='formula' and 'softmax' in r['text']]
        self.assertTrue(any(r['kind']=='image' and r['caption'].startswith('Figure') for r in page['regions']))
        fraction=formulas[0]['fractions'][0]
        print('Stacked fraction',fraction)
        self.assertIn('QK',fraction['numerator'])
        self.assertIn('√',fraction['denominator'])
        page=extract_layout(paper,8)
        grid=next(r for r in page['regions'] if r['kind']=='table')['cells']
        self.assertTrue(any('28.4' in row and '41.0' in row for row in grid))
        bert=extract_layout((SAMPLES/'N19-1423.pdf').read_bytes(),2)
        self.assertEqual(bert['columns'],2)
        print('Rows:',len(grid),'Columns in second paper:',bert['columns'])


if __name__=='__main__':
    if len(sys.argv)>1 and not sys.argv[1].startswith('-'):
        SAMPLES=Path(sys.argv.pop(1))
    unittest.main(verbosity=2)
