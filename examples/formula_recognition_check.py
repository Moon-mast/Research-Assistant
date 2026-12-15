"""Offline checks. Pass an optional read-only contest PDF directory after the script."""
from __future__ import annotations

import base64
import hashlib
from io import BytesIO
from pathlib import Path
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT/'harness'))
import formula_recognition as formula
import paper_layout
sys.path.pop()

SAMPLES = None


def example():
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.lib.utils import ImageReader
    from PIL import Image, ImageDraw
    stream = BytesIO()
    page = Canvas(stream, pagesize=(360, 400))
    page.setFont('Helvetica', 12)
    page.drawString(30, 355, 'E = m c^2')
    page.drawString(30, 300, 'y = x')
    page.setFont('Helvetica', 7)
    page.drawString(57, 306, '12')
    page.setFont('Helvetica', 12)
    page.drawString(30, 240, 'z =')
    page.line(50, 243, 76, 243)
    page.setFont('Helvetica', 9)
    page.drawString(54, 247, 'a+b')
    page.drawString(60, 233, 'c')
    image = Image.new('RGB', (300,50), 'white')
    ImageDraw.Draw(image).text((30,10), 'A = B', fill='black')
    page.drawImage(ImageReader(image), 30, 150, width=150, height=25)
    page.save()
    return paper_layout.extract_layout(stream.getvalue(), 1)


def candidates(layout):
    return [r for r in layout['regions'] if r['kind'] == 'formula']


class FormulaTests(unittest.TestCase):
    def test_glyphs(self):
        self.assertEqual(formula.glyph_latex('α = β₀ + γ²'), r'\alpha = \beta_{0} + \gamma^{2}')
        self.assertEqual(formula.glyph_latex('z = √d_k'), r'z = \sqrt{d_{k}}')
        self.assertEqual(formula.glyph_latex('x_i = y^12 (3)'), r'x_{i} = y^{12}')
        self.assertEqual(formula.glyph_latex('∑_i x_i ≥ 0'), r'\sum_{i} x_{i} \geq 0')
        for value in ('', 'x=(cid:88)', 'x=�', 'x=√', 'y =', r'\input{bad}', 'a=}', 'x='+'q'*1100):
            self.assertFalse(formula.glyph_latex(value), value)

    def test_pdf_layers(self):
        layout = example()
        items = candidates(layout)
        self.assertTrue(layout['preview'].startswith('data:image/jpeg;base64,'))
        self.assertEqual(len(items), 4, items)
        self.assertEqual(items[0]['text'], 'E = m c^2')
        self.assertIn('c^{2}', items[0]['latex'])
        self.assertIn('x^{12}', items[1]['latex'])
        self.assertIn(r'\frac{a+b}{c}', items[2]['latex'])
        self.assertEqual(items[2]['fractions'], [{'numerator':'a+b','denominator':'c'}])
        self.assertTrue(all(r['latexSource']=='glyph' for r in items[:3]))
        self.assertEqual((items[3]['latexSource'],items[3]['latex']), ('none',''))
        self.assertTrue(any(r['kind']=='image' and r['bbox']==items[3]['bbox'] for r in layout['regions']))

    def test_disabled_missing_and_unknown(self):
        for engine, expected in (('', '未启用'), ('pix2tex','未下载'), ('https://invalid','不支持')):
            region = {'kind':'formula','latex':'x=1','latexSource':'glyph','ocrNote':'未启用'}
            with patch.object(formula, '_ENGINE', engine), patch.object(formula, '_assets', side_effect=FileNotFoundError), \
                    patch.object(formula, '_run') as run:
                formula.apply_ocr({'regions':[region]}, threading.Event(), 1)
                run.assert_not_called()
                self.assertEqual(region['latexSource'], 'glyph')
                self.assertIn(expected, region['ocrNote'])

    def test_worker_network_guard(self):
        # Trigger the audit hook directly; no actual socket or connection is made.
        for event in ('socket.connect','socket.getaddrinfo','socket.sendto','subprocess.Popen','os.system'):
            with self.assertRaises(PermissionError):
                formula._offline(event, ())
        for bad in (None, [], ' ', 'unknown', 'x_{', 'x'*2049, r'\write{bad}'):
            self.assertFalse(formula._candidate(bad))

    @patch.object(formula, '_ENGINE', 'pix2tex')
    @patch.object(formula, 'cache_tag', return_value='pix2tex-test')
    def test_mock_crops_budget_and_failure(self, tag):
        # Protocol test only. This is not a measurement of pix2tex accuracy.
        layout = example()
        layout['regions'].extend(dict(candidates(layout)[0]) for _ in range(5))
        items = candidates(layout)
        original = layout['preview']
        with patch.object(formula, '_run', side_effect=TimeoutError):
            formula.apply_ocr(layout, threading.Event(), 45)
            self.assertIn('超时', items[0]['ocrNote'])
            self.assertEqual(items[0]['latexSource'], 'glyph')
            self.assertEqual(items[3]['latexSource'], 'none')
        with patch.object(formula, '_run', return_value=['x=1','','','A=B','','']) as run:
            formula.apply_ocr(layout, threading.Event(), 45)
            images, _, timeout = run.call_args.args
            self.assertEqual((len(images), timeout), (6,25))
            self.assertTrue(all(base64.b64decode(i).startswith(b'\x89PNG') for i in images))
            self.assertEqual([r['latexSource'] for r in items[:4]], ['pix2tex','glyph','glyph','pix2tex'])
            self.assertIn('仅对前', items[-1]['ocrNote'])
            self.assertEqual(layout['preview'], original)

    def test_engine_adapter(self):
        # Exercise the actual worker protocol against a stand-in, without installing
        # packages, writing checkpoints, or adding an audit hook to the test runner.
        from PIL import Image
        import json
        from types import SimpleNamespace
        from unittest.mock import Mock
        image = BytesIO()
        Image.new('L', (80,20), 'white').save(image, 'PNG')
        payload = json.dumps([base64.b64encode(image.getvalue()).decode()]*2).encode()
        output = BytesIO()
        model = Mock(side_effect=[r'x^{2}', 'unknown'])
        cli = SimpleNamespace(LatexOCR=Mock(return_value=model))
        with patch.dict(sys.modules, {'pix2tex':SimpleNamespace(cli=cli)}), \
                patch.object(formula, '_assets', return_value=('config','weights',None,None)), \
                patch.object(sys, 'addaudithook') as audit, \
                patch.object(sys, 'stdin', SimpleNamespace(buffer=BytesIO(payload))), \
                patch.object(sys, 'stdout', SimpleNamespace(buffer=output)):
            formula._worker()
        audit.assert_called_once_with(formula._offline)
        args = cli.LatexOCR.call_args.args[0]
        self.assertTrue(args.no_cuda and args.no_resize)
        self.assertEqual(args.checkpoint, 'weights')
        self.assertEqual(model.call_args.args[0].size, (80,20))
        self.assertEqual(json.loads(output.getvalue()), ['x^{2}', ''])
        with self.assertRaises(FileNotFoundError):
            cli.download_checkpoints()

    def test_kill_worker(self):
        # Real isolated child; no installation, model access or network needed.
        popen = subprocess.Popen
        children = []
        def idle(cmd, **kwargs):
            self.assertIn('-I', cmd)
            self.assertEqual(kwargs['env']['HF_HUB_OFFLINE'], '1')
            self.assertNotIn('OPENAI_API_KEY', kwargs['env'])
            process = popen([sys.executable, '-I','-B','-c','import sys,time;sys.stdin.buffer.read();time.sleep(5)'], **kwargs)
            children.append(process)
            return process
        with patch.object(formula.subprocess, 'Popen', side_effect=idle):
            with self.assertRaises(TimeoutError):
                formula._run(['abc'], threading.Event(), .35)
            self.assertIsNotNone(children[0].poll())

    def test_official_sample(self):
        if SAMPLES is None:
            self.skipTest('pass a read-only contest PDF directory')
        path = SAMPLES/'1706.03762v1.pdf'
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        with patch.object(formula, '_ENGINE', ''):
            third, fourth = [paper_layout.inspect_page(path,digest,i,threading.Event()) for i in (3,4)]
        target = next(r for r in candidates(third) if 'softmax' in r['text'])
        self.assertEqual(target['latexSource'], 'glyph')
        self.assertIn(r'\frac{QK^{T}}{\sqrt{d_{k}}}', target['latex'])
        self.assertEqual(target['latex'].count(r'\frac'), 1)
        self.assertNotIn('(1)', target['latex'])
        self.assertTrue(any(r['kind']=='image' for r in third['regions']))
        multi = next(r['latex'] for r in candidates(fourth) if 'MultiHead' in r['latex'])
        self.assertIn(r'\operatorname{Concat}(head_{1},...,head_{h})', multi)
        self.assertTrue(any('W_{i}^{Q}' in r['latex'] for r in candidates(fourth)))
        self.assertEqual(digest, hashlib.sha256(path.read_bytes()).hexdigest())


if __name__ == '__main__':
    if len(sys.argv)>1 and not sys.argv[1].startswith('-') and not sys.argv[1].startswith('FormulaTests'):
        SAMPLES = Path(sys.argv.pop(1))
    unittest.main(verbosity=2)
