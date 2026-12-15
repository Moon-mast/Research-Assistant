"""Offline navigation regressions; optionally supply the official sample folder."""
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from harness.paper_navigation import navigation

SAMPLES = None


def record(*pages):
    return {'pages':len(pages), 'blocks':[
        {'page':page, 'text':text[i:i+3500]} for page,text in enumerate(pages,1)
        for i in range(0,len(text),3500)]}


def anchor_text(text, anchor):
    return text.encode('utf-16-le')[2*anchor['offset']:].decode('utf-16-le')


class NavigationTests(unittest.TestCase):
    def test_offsets_across_blocks_and_unicode(self):
        page = '📖'+'x'*3491+'\n3.2.2 Multi-Head Attention\nSee [ 1].\nReferences\n[1] Example author.\n'
        nav = navigation(record(page))
        self.assertEqual(nav['headings'][0]['level'],3)
        self.assertTrue(anchor_text(page,nav['headings'][0]).startswith('3.2.2'))
        self.assertTrue(anchor_text(page,nav['references']['1']).startswith('[1] Example'))
        self.assertNotIn('99',nav['references'])

    def test_duplicates_and_appendix_not_linked(self):
        nav = navigation(record('1 Intro\n[4] bare mentions\nReferences\n[1] Example\n[2] Another',
                                '[1] Repeated\nAppendix A\n[3] Other\n2. Question: Why'))
        self.assertEqual(set(nav['references']),{'2'})
        self.assertEqual([h['title'] for h in nav['headings']],['1 Intro','References','Appendix A'])

    def test_missing_or_malformed_bookmarks_do_not_break_text(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'bad.pdf'
            path.write_bytes(b'%PDF-broken')
            nav = navigation(record('摘要\n正文\n1 引言\n参考文献\n[1] 本文献'),path)
            self.assertEqual(nav['source'],'正文识别')
            self.assertEqual(nav['references']['1']['page'],1)
        self.assertFalse(navigation(record(''))['headings'])

    def test_bookmark_with_no_matching_line_is_page_only(self):
        from pypdf import PdfWriter
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'bookmark.pdf'
            writer = PdfWriter()
            writer.add_blank_page(width=500,height=600)
            writer.add_outline_item('Unmatched bookmark',0)
            writer.write(str(path))
            nav = navigation(record('Not a heading'),path)
            self.assertEqual(nav['source'],'PDF 书签')
            self.assertEqual(nav['headings'][0]['page'],1)
            self.assertIsNone(nav['headings'][0]['offset'])

    def test_official(self):
        if not SAMPLES:
            self.skipTest('Pass the official sample folder to run')
        from pypdf import PdfReader
        for filename in ('1706.03762v1.pdf','N19-1423.pdf','UnderstandingDeepLearning_02_09_26_C.pdf'):
            path = SAMPLES/filename
            with path.open('rb') as stream:
                pages=[p.extract_text() or '' for p in PdfReader(stream).pages]
            nav=navigation(record(*pages),path)
            headings=nav['headings']
            print(filename,len(pages),len(headings),len(nav['references']))
            if filename.startswith('1706'):
                section=next(h for h in headings if '3.2.2 Multi-Head Attention' in h['title'])
                self.assertEqual((section['level'],section['page']),(3,4))
                self.assertTrue(anchor_text(pages[3],section).startswith('3.2.2'))
                ref=nav['references']['1']
                self.assertEqual(ref['page'],10)
                self.assertTrue(anchor_text(pages[9],ref).startswith('[1] Jimmy Lei Ba'))
            elif filename.startswith('N19'):
                self.assertEqual(nav['source'],'正文识别')
                self.assertTrue(any('Pre-training BERT' in h['title'] for h in headings))
                self.assertFalse(any('Question:' in h['title'] for h in headings))
            else:
                self.assertEqual(len(pages),541)
                self.assertGreater(len(headings),100)
                self.assertTrue(any(h['page']>500 for h in headings))


if __name__=='__main__':
    if len(sys.argv)>1 and not sys.argv[1].startswith('-'):
        SAMPLES=Path(sys.argv.pop(1))
    unittest.main(verbosity=2)
