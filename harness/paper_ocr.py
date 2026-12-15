"""Offline OCR of sparse PDF pages using PDFium and Windows OCR."""
import base64
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import time


def needs_ocr(page,text):
    count=sum(c.isalnum() for c in text)
    if count<24:return True
    if count>=160:return False
    resources=page.get('/Resources',{})
    if hasattr(resources,'get_object'):resources=resources.get_object()
    objects=resources.get('/XObject',{})
    return any(obj.get_object().get('/Subtype') in ('/Image','/Form') for obj in objects.get_object().values()) if objects else False


def _render_scale(page, image_type, target):
    # For a low-resolution full-page scan, render at its native sampling grid
    # before enlarging. Still render the page, not the embedded image alone.
    width, height = page.get_size()
    try:
        image = next(page.get_objects(filter=[image_type], max_depth=1), None)
        if image is not None:
            left, bottom, right, top = image.get_bounds()
            if (abs(left) < 1 and abs(bottom) < 1 and
                    abs(right-width) < 1 and abs(top-height) < 1):
                x, y = image.get_px_size()
                scale = x / width
                if target / 2 <= scale < target and abs(height*scale-y) < 1:
                    return scale
    except (AttributeError, RuntimeError, ValueError):
        # Older PDFium builds may not expose image geometry.
        pass
    return target


class PdfOCR:
    def __init__(self,raw):
        self.raw=raw;self.document=None

    def close(self):
        if self.document is not None:self.document.close()

    def recognize(self,index,cancel=None):
        if os.name!='nt':raise RuntimeError('自动 OCR 当前需要 Windows 10/11')
        import pypdfium2 as pdfium
        if self.document is None:self.document=pdfium.PdfDocument(self.raw)
        page=self.document[index]
        try:
            from PIL import Image
            width, height = page.get_size()
            target = min(200/72, 2600/max(width, height))
            scale = _render_scale(page, pdfium.raw.FPDF_PAGEOBJ_IMAGE, target)
            with tempfile.TemporaryDirectory(prefix='paper-ocr-') as folder:
                path = Path(folder)/'page.png'
                bitmap = page.render(scale=scale, grayscale=True)
                try:
                    with bitmap.to_pil() as image:
                        if scale < target:
                            size = (round(width*target), round(height*target))
                            with image.resize(size, Image.Resampling.LANCZOS) as enlarged:
                                enlarged.save(path)
                        else:
                            image.save(path)
                finally:
                    bitmap.close()
                return recognize_image(path, cancel)
        finally:page.close()


_HAN = re.compile(r'[\u3400-\u9fff]')


def _line_text(words):
    """Use horizontal gaps only within the same Windows OCR line."""
    parts = []
    for i, (text, x, _, height) in enumerate(words):
        if i:
            prev, left, span, h = words[i-1]
            gap = x - left - span
            # Intra-word gaps are much smaller than a space. Never concatenate
            # bare numbers, table cells, or words across lines.
            tight = 0 <= gap <= max(h, height)*0.18
            split_word = (tight and re.fullmatch('[A-Za-z]+', prev) and
                          re.fullmatch('[A-Za-z]+', text))
            dot = tight and ((prev.endswith(('.', '．')) and text[:1].isdigit()) or
                             (prev[-1:].isdigit() and text.startswith(('.', '．'))))
            han = _HAN.search(prev[-1:]) and _HAN.match(text)
            if not (split_word or dot or han or text in '，。；：！？、）】' or prev in '（【'):
                parts.append(' ')
        parts.append(text)
    # Fold only an observed period between digits, never a comma or a guess.
    return re.sub(r'(?<=\d)．(?=\d)', '.', ''.join(parts))


def _select_result(candidates):
    results = []
    for candidate in candidates:
        text = '\n'.join(_line_text(line) for line in candidate['lines']).replace('\x00', '')
        results.append({'text': text, 'language': candidate['language'], 'engine': 'Windows OCR'})
    usable = [r for r in results if any(c.isalnum() for c in r['text'])]
    if not usable:
        return results[0]
    languages = {r['language'].split('-')[0].lower(): r for r in usable}
    zh, en = languages.get('zh'), languages.get('en')
    if zh:
        # Isolated Han glyphs also occur in misread English math and citations.
        # Prefer Chinese for coherent runs or a substantial share of Han text.
        text = zh['text']
        han = len(_HAN.findall(text))
        if re.search(r'[\u3400-\u9fff]{4}', text) or han*5 >= sum(c.isalpha() for c in text) > 0:
            return zh
    if en and usable[0] in (zh, en):
        def latin(result):
            return len(re.findall(r'[A-Za-z]', result['text']))
        # Avoid switching to a nearly empty alternate pass. If the profile
        # is English and lost most of the text, prefer the bilingual pass.
        if latin(en) and latin(en) >= 0.75 * max(map(latin, usable)):
            return en
        if zh and latin(zh) > latin(en):
            return zh
    return usable[0]


def recognize_image(path,cancel=None):
    if cancel is not None and cancel.is_set():raise RuntimeError('OCR 已取消')
    root=Path(getattr(sys,'_MEIPASS',Path(__file__).resolve().parent.parent))
    script=(root/'assets/windows_ocr.ps1').read_text(encoding='utf-8-sig')
    command=base64.b64encode(script.encode('utf-16le')).decode('ascii')
    exe=Path(os.environ.get('SystemRoot',r'C:\Windows'))/'System32/WindowsPowerShell/v1.0/powershell.exe'
    env={**os.environ,'HARNESS_OCR_IMAGE':str(Path(path).resolve())}
    with tempfile.TemporaryFile() as output,tempfile.TemporaryFile() as errors:
        process=subprocess.Popen([str(exe),'-NoProfile','-NonInteractive','-EncodedCommand',command],
            env=env,stdin=subprocess.DEVNULL,stdout=output,stderr=errors,creationflags=subprocess.CREATE_NO_WINDOW)
        deadline=time.monotonic()+45
        try:
            while process.poll() is None:
                if cancel is not None and cancel.is_set():raise RuntimeError('OCR 已取消')
                if time.monotonic()>deadline:raise RuntimeError('单页 OCR 超时，请检查扫描质量或稍后重试')
                time.sleep(.1)
            output.seek(0);errors.seek(0)
            if process.returncode:raise RuntimeError(errors.read(3000).decode('utf-8',errors='replace').strip() or 'Windows OCR 启动失败')
            if cancel is not None and cancel.is_set():raise RuntimeError('OCR 已取消')
            result=json.loads(output.read(8_000_000).decode('utf-8-sig'))
            return _select_result(result['candidates'])
        finally:
            if process.poll() is None:process.kill();process.wait(timeout=5)


def extract_pdf(reader,raw,max_chars,cancel=None,progress=None,only_pages=None):
    ocr=PdfOCR(raw);blocks=[];blank=[];chars=0;recognized=[];errors=[]
    try:
        for number,page in enumerate(reader.pages,1):
            if only_pages is not None and number not in only_pages:continue
            if cancel is not None and cancel.is_set():raise RuntimeError('导入已取消')
            text=(page.extract_text() or '').replace('\x00','');source='native';language=''
            if needs_ocr(page,text):
                if progress:progress(number,len(reader.pages),True)
                try:
                    result=ocr.recognize(number-1,cancel)
                    if sum(c.isalnum() for c in result['text'])>sum(c.isalnum() for c in text):
                        text=result['text'];source='ocr';language=result['language'];recognized.append(number)
                except Exception as exc:
                    if cancel is not None and cancel.is_set():raise RuntimeError('OCR 已取消') from exc
                    errors.append({'page':number,'error':str(exc)})
            elif progress:progress(number,len(reader.pages),False)
            chars+=len(text)
            if chars>max_chars:raise ValueError(f'论文文本超过当前导入上限（{max_chars} 字符），请拆分；未截断或上传内容')
            if not text.strip():blank.append(number)
            for start in range(0,len(text),3500):
                part=text[start:start+3500]
                if part.strip():blocks.append({'id':f'p{number}b{start//3500+1}','page':number,'text':part,'text_source':source,'ocr_language':language})
        if cancel is not None and cancel.is_set():raise RuntimeError('导入已取消')
        return {'blocks':blocks,'blank_pages':blank,'chars':chars,'ocr_pages':recognized,'ocr_errors':errors}
    finally:ocr.close()
