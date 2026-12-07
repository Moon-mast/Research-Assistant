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
        self.assertIn('GraphWidget',' '.join(b['text'] for b in paper['blocks'] if b['page']==2))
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
