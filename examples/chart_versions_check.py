"""Offline checks using only temporary papers, CSVs and native exports."""
import hashlib
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from harness.desktop import DesktopStore
from harness.paper_workspace import PaperWorkspaceMixin
from harness.research_discovery import ResearchDiscoveryMixin
from harness.research_versions import MAX_DIFF_ITEMS, MAX_DIFF_PAGES, MAX_DIFF_BLOCKS, MAX_DIFF_CHARS
from harness.research_workspace import ResearchWorkspaceMixin


class LocalBridge(PaperWorkspaceMixin, ResearchWorkspaceMixin, ResearchDiscoveryMixin):
    def __init__(self, root):
        self.store = DesktopStore(root)
        self._lock = threading.RLock()
        self._research_export_paths = set()


class ChartVersionsCheck(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=ROOT / 'build')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.bridge = LocalBridge(self.root / 'state')
        self.source = self.root / 'experiment.csv'

    def chart(self, content, *args):
        self.source.write_text(content, encoding='utf-8-sig')
        data = self.source.read_bytes()
        result = self.bridge.research_csv(str(self.source), *args)
        self.assertTrue(result['ok'], result)
        report = self.bridge._research_report(result['report_id'])
        self.assertIn('数据分析', report['title'])
        self.assertEqual(self.source.read_bytes(), data)
        self.assertEqual(report['source_sha256'], hashlib.sha256(data).hexdigest())
        self.assertTrue(self.bridge.research_image(report['id'])['url'].startswith('data:image/png'))
        return report

    def test_default_and_manual_dialog(self):
        self.source.write_text('step,acc\n1,0.5\n2,0.9\n', encoding='utf-8')
        window = Mock()
        window.create_file_dialog.side_effect = [[str(self.source)], [str(self.source)], None]
        with patch.dict(sys.modules, webview=Mock(windows=[window])):
            self.assertEqual(self.bridge.research_csv_choose()['chart_type'], 'line')
            self.assertEqual(self.bridge.research_csv_choose('bar')['chart_type'], 'bar')
            self.assertTrue(self.bridge.research_csv_choose()['cancelled'])
        self.assertEqual(len(self.bridge.store.read('research_reports', [])), 2)

    def test_statistics_and_caption_have_different_scopes(self):
        data = 'epoch,accuracy,loss\n1,0.7,0.9\n2,0.9,0.4\n3,nan,0.2\n'
        report = self.chart(data)
        part = report['sections'][0]
        self.assertEqual(part['table']['rows'][0]['cells'][1], '2')
        self.assertIn('末减首约为 0.2', part['paragraphs'][0]['text'])
        data = 'step,x\n1,0\n2,-4\n3,inf\n4,\n5,bad\n' + ''.join(f'{i},1\n' for i in range(6, 31)) + '31,999\n'
        part = self.chart(data)['sections'][0]
        cells = part['table']['rows'][0]['cells']
        self.assertEqual(cells[1:4], ['28', '-4', '999'])
        self.assertEqual(cells[-1], '3')
        caption = part['paragraphs'][0]['text']
        self.assertIn('第 2 行「2」=-4', caption)
        self.assertIn('第 30 行「30」=1', caption)
        self.assertNotIn('999', caption)
        self.assertNotIn('增长', caption)

    def test_auto_selection_and_manual_override(self):
        for labels, kind in [(('0', '2', '1'), 'bar'), (('1', '1'), 'bar'),
                             (('2026-01-02', '2026-01-03'), 'line'), (('only',), 'bar')]:
            report = self.chart('x,y\n' + ''.join(x + ',0\n' for x in labels))
            self.assertEqual(report['chart_type'], kind)
        categories = 'model,score\nA,-8\nB,3\n'
        self.assertEqual(self.chart(categories, 'line')['chart_type'], 'line')
        self.assertEqual(self.chart('step,x\n1,-3\n2,-1\n', 'bar')['chart_type'], 'bar')
        report = self.chart('x,a,b,c,d,e,f\nA,1,2,3,4,5,6\n')
        self.assertEqual(len(report['sections'][0]['table']['rows']), 5)
        self.assertIn('未纳入：f', report['scope'][-1])

    def test_extreme_values_and_missing_points(self):
        report = self.chart('step,x,y\n1,1e300,0\n2,3,NaN\n3,-1e300,0\n')
        table = report['sections'][0]['table']
        self.assertEqual(table['rows'][0]['cells'][4], '1')
        self.assertEqual(table['rows'][1]['cells'][-1], '1')
        from PIL import Image
        with Image.open(self.bridge.store.root / 'research-images' / (report['id'] + '.png')) as image:
            # No orange stroke from the first point to the last through the missing middle point.
            colors = image.crop((730, 100, 920, 650)).getcolors(200_000)
            self.assertNotIn((185, 85, 24), {color for _, color in colors})

    def test_native_exports_contain_chart_and_caption(self):
        from docx import Document
        from pypdf import PdfReader
        for csv, kind in [('model,score\nA,-8\nB,3\n', '柱状图'), ('step,x\n1,-8\n2,3\n', '折线图')]:
            report = self.chart(csv)
            for fmt in ('pdf', 'docx'):
                export = self.bridge.research_export(report['id'], fmt)
                self.assertTrue(export['ok'], export)
                self.assertTrue(Path(export['path']).is_relative_to(self.root))
                if fmt == 'pdf':
                    pdf = PdfReader(export['path'])
                    self.assertTrue(any(len(page.images) for page in pdf.pages))
                    text = ''.join(page.extract_text() for page in pdf.pages)
                else:
                    doc = Document(export['path'])
                    self.assertEqual(len(doc.inline_shapes), 1)
                    text = ''.join(p.text for p in doc.paragraphs)
                for phrase in (kind, '图注', '最小', '-8', '最大'):
                    self.assertIn(phrase, text)

    def test_invalid_input_never_registers_a_report(self):
        for data in (b'', b'\xff', b'x,y\n', b'x,y\na,NaN\nb,inf\n', b'x,y\na,=2+3\n',
                     b'x,x\n1,3\n', b'x,y\n,1\n', b'x,y\nA,1,2\n', b'x,y\n"A,1\n',
                     b'x,y\n' + b'A,\n' * 30 + b'B,4\n', b'x,y\n' + b'A,0\n' * 50001,
                     b'x' * (4 * 1024 * 1024 + 1)):
            self.source.write_bytes(data)
            self.assertFalse(self.bridge.research_csv(str(self.source))['ok'], data[:60])
        self.source.write_text('x,y\nA,4\n', encoding='utf-8')
        self.assertFalse(self.bridge.research_csv(str(self.source), 'pie')['ok'])
        with patch('PIL.Image.Image.save', side_effect=OSError('disk full')):
            self.assertFalse(self.bridge.research_csv(str(self.source))['ok'])
        self.assertFalse(self.bridge.store.read('research_reports', []))
        self.assertFalse(list(self.bridge.store.root.rglob('*.png')))

    def paper(self, key, blocks, pages=3):
        ident = key * 32
        self.bridge._paper_save({'id': ident, 'title': key, 'revision': key * 32, 'pages': pages,
                                 'blocks': [{'page': page, 'text': text} for page, text in blocks]})
        return ident

    def test_diff_is_read_only_and_tracks_shifted_pages(self):
        a = self.paper('a', [(1, 'removed'), (1, 'same   text'), (2, 'x' * 500 + ' old'), (2, 'end')])
        b = self.paper('b', [(1, 'same\ntext'), (2, 'x' * 500 + ' new'), (3, 'end'), (3, 'added')])
        self.bridge.store.write('research_version_choices', ['keep both'])
        with patch.object(self.bridge.store, 'write', side_effect=AssertionError('unexpected write')):
            result = self.bridge.research_version_diff(a, b)
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['counts'], dict(added=1, removed=1, changed=1, moved=1, unchanged=1))
        changes = {c['kind']: c for c in result['changes']}
        self.assertEqual(changes['moved']['left']['page'], 2)
        self.assertEqual(changes['moved']['right']['page'], 3)
        self.assertIn('old', changes['changed']['left']['text'])
        self.assertIn('new', changes['changed']['right']['text'])
        self.assertIsNone(changes['added']['left'])
        self.assertIsNone(changes['removed']['right'])
        self.assertEqual(len(self.bridge.papers_list()['items']), 2)

    def test_diff_limits_missing_and_equal_text(self):
        a = self.paper('a', [(1, 'text')])
        b = self.paper('b', [(1, '  text  ')])
        diff = self.bridge.research_version_diff
        self.assertEqual(diff(a, b)['total'], 0)
        for other in (a, 'missing', 'd' * 32, self.paper('c', [(1, ' ')]),
                      self.paper('e', [(1, 'text')], MAX_DIFF_PAGES + 1),
                      self.paper('f', [(1, 'z' * (MAX_DIFF_CHARS + 1))]),
                      self.paper('0', [(1, 'z')] * (MAX_DIFF_BLOCKS + 1))):
            self.assertFalse(diff(a, other)['ok'])
        many = self.paper('1', [(1, str(i)) for i in range(MAX_DIFF_ITEMS + 2)])
        result = diff(a, many)
        self.assertTrue(result['truncated'])
        self.assertEqual(len(result['changes']), MAX_DIFF_ITEMS)
        self.assertEqual(result['total'], MAX_DIFF_ITEMS + 2)


if __name__ == '__main__':
    unittest.main(verbosity=2)
