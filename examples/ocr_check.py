"""Real offline OCR, mixed PDF import, cancellation and retry regression checks."""
import hashlib
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from assistant_web import Bridge
from harness.desktop import DesktopStore
from harness.paper_ocr import _line_text, _select_result, recognize_image


class OCRStrategyCheck(unittest.TestCase):
    def test_word_gaps_do_not_invent_numbers(self):
        self.assertEqual(_line_text([('New',0,32,20), ('Y',40,12,20), ('ork',54,29,16)]), 'New York')
        self.assertEqual(_line_text([('中',0,20,20), ('文',22,20,20)]), '中文')
        self.assertEqual(_line_text([('7',0,10,20), ('35',12,20,20)]), '7 35')
        for mark in ('.', '．', '，', ',', '。', '·'):
            words = [('7',0,10,20), (mark,12,4,4), ('35',18,20,20)]
            if mark in ('.', '．'):
                self.assertEqual(_line_text(words), '7.35')
            else:
                self.assertIn(mark, _line_text(words))
                self.assertNotIn('7.35', _line_text(words))
        self.assertEqual(_line_text([('7.',0,14,20), ('35',42,20,20)]), '7. 35')
        self.assertEqual(_line_text([('O．35',0,30,20)]), 'O．35')

    def test_language_candidates(self):
        def candidate(tag, text):
            return {'language':tag, 'lines':[[[text,0,240,20]]]}
        en = candidate('en-GB', 'Experimental results')
        zh = candidate('zh-Hans-CN', 'Experimen丨al results')
        mixed = candidate('zh-Hans-CN', '实验结果分析 Experimental results')
        for options, expected in [([zh,en],en), ([en,mixed],mixed), ([zh],zh),
                                  ([candidate('en-US',''),zh],zh), ([candidate('en-US','a'),zh],zh)]:
            self.assertEqual(_select_result(options)['language'], expected['language'])

    def test_process_timeout_and_cancel_cleanup(self):
        for cancelled, message in [(False,'超时'), (True,'取消')]:
            with patch('harness.paper_ocr.subprocess.Popen') as launch, \
                    patch('harness.paper_ocr.time.monotonic', side_effect=[0,46]):
                event = threading.Event()
                def poll():
                    if cancelled: event.set()
                    return None
                launch.return_value.poll.side_effect = poll
                with self.assertRaisesRegex(RuntimeError, message):
                    recognize_image(ROOT/'unused.png', event)
                launch.return_value.kill.assert_called_once()
                launch.return_value.wait.assert_called_once_with(timeout=5)


class OCRCheck(unittest.TestCase):
    def setUp(self):
        from PIL import Image,ImageDraw,ImageFont
        from reportlab.pdfgen.canvas import Canvas
        from reportlab.lib.utils import ImageReader
        self.tmp=tempfile.TemporaryDirectory(dir=ROOT/'build');self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.file=self.root/'scan.pdf'
        im=Image.new('RGB',(1800,900),'white');d=ImageDraw.Draw(im);font=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',58)
        d.text((80,100),'科研论文扫描测试',font=font,fill='black');d.text((80,260),'GraphWidget research Dataset A',font=font,fill='black')
        c=Canvas(str(self.file),pagesize=(600,800));c.setFont('Helvetica',12)
        for i in range(8):c.drawString(40,730-i*25,'Native text document comprehension and research evidence Dataset B.')
        c.showPage();c.drawImage(ImageReader(im),0,200,width=600,height=300);c.save();im.close()
        self.b=Bridge(DesktopStore(self.root/'state'));self.addCleanup(self.b._shutdown)

    def test_real_mixed_page_ocr_and_persistence(self):
        before=hashlib.sha256(self.file.read_bytes()).hexdigest()
        result=self.b.paper_import(str(self.file),research=True);self.assertTrue(result['ok'],result)
        paper=self.b._paper_record(result['id'])
        self.assertEqual(paper['ocr_pages'],[2]);self.assertEqual(paper['blank_pages'],[])
        self.assertEqual({b['text_source'] for b in paper['blocks']},{'native','ocr'})
        scan = ' '.join(b['text'] for b in paper['blocks'] if b['page']==2)
        self.assertIn('GraphWidget', scan)
        if any(b['ocr_language'].startswith('zh') for b in paper['blocks'] if b['page']==2):
            self.assertIn('科研论文扫描测试', scan)
        self.assertEqual(hashlib.sha256(self.file.read_bytes()).hexdigest(),before)
        self.assertEqual((self.b.store.root/'paper-files'/(paper['id']+'.pdf')).read_bytes(),self.file.read_bytes())
        other=Bridge(DesktopStore(self.b.store.root));self.addCleanup(other._shutdown)
        self.assertEqual(other._paper_record(paper['id'])['ocr_pages'],[2])

    def test_partial_failure_can_retry_missing_pages(self):
        with patch('harness.paper_ocr.PdfOCR.recognize',side_effect=RuntimeError('fixture OCR unavailable')):
            r=self.b.paper_import(str(self.file),research=True)
        self.assertTrue(r['ok'],r);paper=self.b._paper_record(r['id'])
        self.assertEqual(paper['blank_pages'],[2]);self.assertEqual(paper['ocr_errors'][0]['page'],2)
        started=self.b.research_ocr([r['id']]);self.assertTrue(started['ok'],started)
        end=time.monotonic()+30
        while time.monotonic()<end:
            state=self.b.research_job(started['job_id'])['job']
            if state['status'] not in ('running','cancelling'):break
            time.sleep(.1)
        self.assertEqual(state['status'],'completed',state)
        paper=self.b._paper_record(r['id']);self.assertEqual(paper['ocr_pages'],[2]);self.assertEqual(paper['blank_pages'],[])

    def test_cancel_does_not_commit_partial_import(self):
        event=threading.Event()
        def stop(*args):event.set();return {'text':'Recognized content','language':'en-US'}
        with patch('harness.paper_ocr.PdfOCR.recognize',side_effect=stop):
            result=self.b.paper_import(str(self.file),research=True,cancel=event)
        self.assertFalse(result['ok']);self.assertIn('取消',result['msg']);self.assertEqual(self.b.papers_list()['items'],[])


if __name__=='__main__':unittest.main(verbosity=2)
