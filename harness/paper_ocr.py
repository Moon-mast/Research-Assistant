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
            width,height=page.get_size();scale=min(2.8,2600/max(width,height))
            bitmap=page.render(scale=scale)
            try:
                with tempfile.TemporaryDirectory(prefix='paper-ocr-') as folder:
                    path=Path(folder)/'page.png';image=bitmap.to_pil()
                    try:image.save(path)
                    finally:image.close()
                    return recognize_image(path,cancel)
            finally:bitmap.close()
        finally:page.close()


def recognize_image(path,cancel=None):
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
            result=json.loads(output.read(1000000).decode('utf-8-sig'))
            text=re.sub(r'(?<=[\u4e00-\u9fff]) +(?=[\u4e00-\u9fff])','',result['text'].replace('\x00',''))
            return {'text':text,'language':result['language'],'engine':'Windows OCR'}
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
