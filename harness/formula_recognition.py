"""Local, unverified formula candidates. No model import or download by default.

Opt in before starting the source application with HARNESS_FORMULA_OCR=pix2tex.
Install a trusted pix2tex and its standard model/checkpoints/weights.pth in the
same Python environment beforehand. The optional CPU worker gets only crops.
"""
from __future__ import annotations

import base64
import hashlib
import importlib.util
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import unicodedata


_SYMBOLS = dict(zip('αβγδεζηθικλμνξοπρστυφχψω',
                    'alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi o pi rho sigma tau upsilon phi chi psi omega'.split()))
_SYMBOLS.update(dict(zip('ΓΔΘΛΞΠΣΥΦΨΩ', 'Gamma Delta Theta Lambda Xi Pi Sigma Upsilon Phi Psi Omega'.split())))
_SYMBOLS.update(dict(zip('∑∏∫∂∇∞∝≈≠≤≥±×·⋅÷∈∉⊂⊆∪∩∅→←⇒↔⊤⊥…⋯ℓϵϕ',
                         'sum prod int partial nabla infty propto approx neq leq geq pm times cdot cdot div in notin subset subseteq cup cap emptyset to leftarrow Rightarrow leftrightarrow top perp ldots cdots ell varepsilon varphi'.split())))
_SCRIPTS = {'^': '⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱ', '_': '₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ'}
_BAD = re.compile(r'\(cid:|[\x00-\x08\x0b-\x1f\x7f\ufffd\ue000-\uf8ff]|\\(?:input|include|write|read|openin|openout|catcode|def|usepackage|href|url|csname|special)\b', re.I)


def _candidate(value):
    """Sanity checks, not a TeX sandbox. Never execute or render the result."""
    if not isinstance(value, str) or not 0 < len(value) <= 2048 or _BAD.search(value):
        return ''
    value = value.strip()
    if value.startswith('$') and value.endswith('$'):
        value = value.strip('$').strip()
    if not re.search(r'[a-zA-Z0-9α-ωΑ-Ω]', value) or value.lower() in ('none', 'null', 'error', 'unknown'):
        return ''
    depth = 0
    for c in re.sub(r'\\[{}]', '', value):
        depth += (c == '{') - (c == '}')
        if depth < 0 or depth > 32:
            return ''
    return '' if depth or re.search(r'[_^]\s*$|\{\s*\}', value) else value


def glyph_latex(text):
    """Convert observed symbols and script runs, without guessing missing glyphs."""
    if len(text) > 1024 or _BAD.search(text):
        return ''
    text = text.strip().replace('−', '-').replace('∗', '*').replace('′', "'")
    for marker, chars in _SCRIPTS.items():
        text = re.sub(f'[{chars}]+', lambda m: marker+'{'+unicodedata.normalize('NFKC', m[0]).replace('−','-')+'}', text)
    # Remove a separately printed equation number, never the sole RHS (e.g. x = (2)).
    text = re.sub(r'(?<=[\w)}\]])\s+\(\d+[a-z]?\)$', '', text)
    if re.search(r'[\u4e00-\u9fff]|\b[a-zA-Z]{2,}\s+[a-zA-Z]{3,}\s+[a-zA-Z]{2,}\b', text):
        return ''
    text = re.sub(r'([_^])\s*([a-zA-Z0-9α-ωΑ-Ω]+)', r'\1{\2}', text)
    text = re.sub(r'√\s*\(([^()]+)\)', r'\\sqrt{\1}', text)
    text = re.sub(r'√\s*([a-zA-Z0-9α-ωΑ-Ω](?:[_^]\{[^{}]+\})*)', r'\\sqrt{\1}', text)
    if '√' in text:
        return ''
    text = ''.join('\\'+_SYMBOLS[c]+' ' if c in _SYMBOLS and c != 'ο' else ('o' if c == 'ο' else c) for c in text)
    text = re.sub(r'(?<![\\\w])(sin|cos|log|ln|exp|lim|max|min|tan)(?!\w)', r'\\\1', text)
    text = re.sub(r'(?<![\\\w])([A-Za-z]{3,})(?=\s*\()', r'\\operatorname{\1}', text)
    text = re.sub(r'^where\s+', r'\\text{where}\\quad ', text)
    text = re.sub(r'(?<!\\)([%&#])', r'\\\1', text)
    text = re.sub(r'\s+([,)}_^])', r'\1', text)
    text = re.sub(r'\s+', ' ', text).strip()
    if re.search(r'[=+\-*/]\s*$|^[=]|(?<!\\)\$(?!$)', text.strip('$')):
        return ''
    return _candidate(text)


_ENGINE = os.environ.get('HARNESS_FORMULA_OCR', '').strip().lower()
_LIMIT = 6


def _assets():
    spec = importlib.util.find_spec('pix2tex')
    if not spec or not spec.origin:
        raise FileNotFoundError
    root = Path(spec.origin).resolve().parent
    # Package releases differ in whether settings/checkpoints live under model/.
    def local(*options):
        for name in options:
            path = root/name
            if path.is_file() and path.stat().st_size:
                return path
        raise FileNotFoundError
    return (local('model/settings/config.yaml', 'settings/config.yaml'),
            local('model/checkpoints/weights.pth', 'checkpoints/weights.pth'),
            local('dataset/tokenizer.json', 'model/dataset/tokenizer.json'), local('cli.py'))


def cache_tag():
    if not _ENGINE:
        return 'glyph'
    if _ENGINE != 'pix2tex' or getattr(sys, 'frozen', False):
        return 'unsupported'
    try:
        metadata = [(str(p), p.stat().st_size, p.stat().st_mtime_ns) for p in _assets()]
    except (ImportError, OSError, ValueError):
        return 'pix2tex-missing'
    return 'pix2tex-'+hashlib.sha256(repr(metadata).encode()).hexdigest()[:20]


def _offline(event, args):
    # Applies only inside the dedicated engine worker. Dependencies must be trusted.
    if event in ('socket.connect', 'socket.sendto', 'socket.sendmsg', 'socket.bind',
                 'socket.getaddrinfo', 'socket.gethostbyname', 'socket.gethostbyaddr', 'socket.getnameinfo'):
        raise PermissionError('offline formula OCR')
    if event in ('subprocess.Popen', 'os.system', 'os.spawn', 'os.exec'):
        raise PermissionError('offline formula OCR')


def _worker():
    import argparse
    import contextlib
    sys.addaudithook(_offline)
    crops = json.loads(sys.stdin.buffer.read(8_000_001))
    if not isinstance(crops, list) or not 1 <= len(crops) <= _LIMIT:
        raise ValueError
    config, weights, _, _ = _assets()
    with contextlib.redirect_stdout(sys.stderr):
        from PIL import Image
        from pix2tex import cli
        # Some releases check optional image-resizer weights even when disabled.
        # Never let that path invoke the downloader, even with networking blocked.
        def no_download(*args, **kwargs):
            raise FileNotFoundError('local weights required')
        cli.download_checkpoints = no_download
        model = cli.LatexOCR(argparse.Namespace(config=str(config), checkpoint=str(weights),
                                                 no_cuda=True, no_resize=True))
        results = []
        for crop in crops:
            try:
                with Image.open(BytesIO(base64.b64decode(crop, validate=True)), formats=['PNG']) as image:
                    results.append(_candidate(model(image.convert('RGB'), resize=False)))
            except Exception:
                results.append('')
    sys.stdout.buffer.write(json.dumps(results, ensure_ascii=False).encode('utf-8'))


def _run(crops, cancel, timeout):
    env = {k:v for k,v in os.environ.items() if k.upper() in
           ('SYSTEMROOT','WINDIR','TEMP','TMP','SYSTEMDRIVE','USERPROFILE','LOCALAPPDATA','APPDATA','PATH')}
    env.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1',
               NO_ALBUMENTATIONS_UPDATE='1', ALBUMENTATIONS_OFFLINE='1', OMP_NUM_THREADS='2', CUDA_VISIBLE_DEVICES='')
    cmd = [sys.executable, '-I', '-B', '-X', 'utf8', str(Path(__file__).resolve())]
    payload = json.dumps(crops).encode('ascii')
    if len(payload) > 8_000_000:
        raise ValueError
    deadline = time.monotonic()+timeout
    with subprocess.Popen(cmd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) as proc:
        try:
            while True:
                remaining = deadline-time.monotonic()
                if remaining <= 0 or cancel.is_set():
                    raise TimeoutError
                try:
                    output, _ = proc.communicate(payload, timeout=min(.2, remaining))
                    break
                except subprocess.TimeoutExpired:
                    payload = None
            if proc.returncode or len(output) > 65536:
                raise ValueError
            results = json.loads(output)
            if not isinstance(results, list) or len(results) != len(crops):
                raise ValueError
            return [_candidate(s) for s in results]
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()


def apply_ocr(layout, cancel, timeout):
    """Run outside the parser so a stalled model cannot discard the parsed page."""
    formulas = [r for r in layout['regions'] if r['kind'] == 'formula']
    if not formulas or not _ENGINE:
        return
    tag = cache_tag()
    if tag == 'unsupported':
        note = '本运行环境不支持所选公式引擎。'
    elif tag == 'pix2tex-missing':
        note = '缺少本地 pix2tex、配置或权重；未下载。'
    else:
        note = '本机 pix2tex 未返回可用转写。'
        try:
            from PIL import Image
            crops = []
            with Image.open(BytesIO(base64.b64decode(layout['preview'].split(',',1)[1]))) as image:
                sx, sy = image.width/layout['width'], image.height/layout['height']
                for region in formulas[:_LIMIT]:
                    x,y,r,b = region['bbox']
                    crop = image.crop((int(x*sx),int(y*sy),round(r*sx),round(b*sy)))
                    buf = BytesIO()
                    crop.convert('L').save(buf, 'PNG')
                    crops.append(base64.b64encode(buf.getvalue()).decode('ascii'))
            results = _run(crops, cancel, min(25, timeout))
            for region, latex in zip(formulas, results):
                if latex:
                    region.update(latex=latex, latexSource='pix2tex', ocrNote='本机识别，未经人工核验。')
        except TimeoutError:
            note = '本机 pix2tex 超时，已停止。'
        except Exception:
            note = '本机 pix2tex 运行失败，请检查离线环境和模型。'
        if cancel.is_set():
            raise ValueError('解析已取消')
    for index, region in enumerate(formulas):
        if region['latexSource'] != 'pix2tex':
            region['ocrNote'] = note if index < _LIMIT else f'每页仅对前 {_LIMIT} 个候选运行公式 OCR。'


if __name__ == '__main__':
    _worker()
