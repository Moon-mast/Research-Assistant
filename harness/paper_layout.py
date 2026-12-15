"""Page-local layout inspection. The parser runs in a cancellable child, offline.

Coordinates are PDF points from the top-left of the displayed page. Heuristic regions
are explicitly labelled; they never replace original evidence or edited graph nodes.
"""
from __future__ import annotations

import base64
from collections import defaultdict
import hashlib
from io import BytesIO
import json
import math
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
import tempfile
import time

if __package__:
    from . import formula_recognition as formulas
else:
    # -I excludes even the script directory. Only add the trusted sibling module.
    sys.path.append(str(Path(__file__).resolve().parent))
    import formula_recognition as formulas
    sys.path.pop()

VERSION='2-'+formulas.cache_tag()
MAX_OUTPUT=6_000_000
CAPTION=re.compile(r'^(?:Fig(?:ure)?\.?|Table|图|表)\s*(?:[A-Z]?\d+[a-z]?|[IVX]+)\s*(?:[.：:\-–]|(?=[\u4e00-\u9fff]))',re.I)
MATH=re.compile(r'[=≠∝≈∫∑∏√≤≥∇]|\\(?:sum|frac|int|sqrt)\b|\$[^$]+\$')


def _bbox(items):
    return (min(v['x0'] for v in items),min(v['top'] for v in items),
            max(v['x1'] for v in items),max(v['bottom'] for v in items))


def _center(word):
    return (word['x0']+word['x1'])/2


def _rows(words):
    rows=[]
    for word in sorted(words,key=lambda w:(w['top'],w['x0'])):
        if not rows or abs(word['top']-rows[-1][0]['top'])>3.2:
            rows.append([])
        rows[-1].append(word)
    for row in rows:
        row.sort(key=lambda w:w['x0'])
    return rows


def _split(rows,width):
    """Find a persistent central gutter with text on both sides, ignoring isolated spans."""
    best,divider=0,None
    for step in range(43,58):
        x=width*step/100
        both=blocked=0
        for row in rows:
            if len(row)<2 or row[0]['x0']>x-25 or row[-1]['x1']<x+25:
                continue
            if any(w['x0']<x+4 and w['x1']>x-4 for w in row):
                blocked+=1
            else:
                both+=1
        score=both-2*blocked-abs(step-50)*.12
        if both>=5 and both>=len(rows)*.28 and score>best:
            best,divider=score,x
    return divider


def _ordered(rows,divider):
    left,right=[],[]
    for row in rows:
        if not divider:
            yield '正文',row
            continue
        a=[w for w in row if _center(w)<divider]
        b=[w for w in row if _center(w)>=divider]
        if a and b and b[0]['x0']-a[-1]['x1']<8:
            yield from left
            yield from right
            left.clear()
            right.clear()
            yield '跨栏',row
        else:
            if a:
                left.append(('左栏',a))
            if b:
                right.append(('右栏',b))
    yield from left
    yield from right


def _word(word):
    """Recover visibly raised/lowered small glyphs; do not synthesize missing symbols."""
    chars=word.get('chars',[])
    if len(chars)<2:
        return word['text']
    size=max(c.get('size',0) for c in chars)
    large=[c for c in chars if c.get('size',0)>=size*.9]
    baseline=statistics.median(c['bottom'] for c in large)
    rendered=[]
    previous=''
    for c in chars:
        prefix=''
        if c.get('size',0)<size*.85 and baseline-c['bottom']>1.5:
            prefix='^'
        elif c.get('size',0)<size*.85 and c['bottom']-baseline>size*.06:
            prefix='_'
        if prefix and previous!=prefix:
            rendered.append(prefix)
        rendered.append(c['text'])
        previous=prefix
    return ''.join(rendered)


def _line(row):
    return re.sub(r'(?<=[\u4e00-\u9fff]) (?=[\u4e00-\u9fff])','',' '.join(_word(w) for w in row)).strip()


def _fractions(page,box,nearby):
    x,y,right,bottom=box
    for rule in (page.lines[:1000]+page.rects[:500]):
        left,stop,bar=rule['x0'],rule['x1'],rule['top']
        if not (4<=stop-left<200 and abs(rule['bottom']-bar)<.8 and
                x-3<=left<=right+8 and y<=bar<=bottom):
            continue
        glyphs=[c for c in nearby if left-.5<=_center(c)<=stop+.5 and bar-19<c['top']<bar+11]
        upper=[c for c in glyphs if c['bottom']<=bar+1 and c['text']!='√']
        lower=[c for c in glyphs if c['top']>=bar-1 or (c['text']=='√' and c['bottom']>=bar)]
        if upper and lower:
            def part(chars):
                chars=sorted(chars,key=lambda c:c['x0'])
                return _word({'chars':chars,'text':''.join(c['text'] for c in chars)})
            yield left,stop,{'numerator':part(upper),'denominator':part(lower)}


def _formula(page,row,box,text):
    # The text layer may split a script or either half of a fraction into other rows.
    x,y,right,bottom=box
    chars=[c for w in row for c in w['chars'] if c['text'].strip()]
    size=statistics.median(c['size'] for c in chars)
    baseline=statistics.median(c['bottom'] for c in chars)
    nearby=[c for c in page.chars if x-3<=_center(c)<=right+80 and
            y-12<c['bottom'] and c['top']<bottom+12 and c['text'].strip()]
    # A radical's overline inside a denominator is not a second fraction bar.
    bars=[]
    for item in sorted(_fractions(page,box,nearby),key=lambda v:v[0]-v[1]):
        if not any(l<=item[0]+.5 and r>=item[1]-.5 for l,r,_ in bars):
            bars.append(item)
        if len(bars)==8:
            break
    bars.sort(key=lambda v:v[0])
    parts=[]
    for left,stop,fraction in bars:
        right=max(stop,right)
        a,b=(formulas.glyph_latex(v) for v in fraction.values())
        if a and b:
            parts.append((left,stop,r'\frac{'+a+'}{'+b+'}'))
    row_ids={id(c) for c in chars}
    scripts=[c for c in nearby if id(c) not in row_ids and .4*size<c['size']<.86*size and
             .06*size<abs(baseline-c['bottom'])<.8*size and x<=c['x0']<right+size]
    if scripts:
        right=max(right,max(c['x1'] for c in scripts))
    candidate=text
    if bars or scripts:
        runs=[]
        run=[]
        for c in sorted(chars+scripts,key=lambda c:c['x0']):
            if any(l-.5<=_center(c)<=r+.5 for l,r,_ in bars):
                continue
            if run and (c['x0']-run[-1]['x1']>size*.2 or any(run[-1]['x0']<l<c['x0'] for l,_,_ in bars)):
                runs.append(run)
                run=[]
            run.append(c)
        if run:
            runs.append(run)
        spans=[(r[0]['x0'],_word({'chars':r,'text':r[0]['text']})) for r in runs]
        spans.extend((left,part) for left,_,part in parts)
        candidate=' '.join(v for _,v in sorted(spans))
    latex=formulas.glyph_latex(candidate) if len(parts)==len(bars) else ''
    return {'kind':'formula','text':text,'bbox':(x-3,y-12,right+3,bottom+12),
            'method':'数学符号与字形位置','fractions':[f for _,_,f in bars],
            'latex':latex,'latexSource':'glyph' if latex else 'none','ocrNote':'未启用专业公式 OCR。'}


def _inside(box,outer):
    x=(box[0]+box[2])/2
    y=(box[1]+box[3])/2
    return outer[0]-2<=x<=outer[2]+2 and outer[1]-2<=y<=outer[3]+2


def _open_grid(rows,box):
    """Infer separators by repeated horizontal whitespace, keeping missing cells empty."""
    selected=[[w for w in row if _inside(_bbox([w]),box)] for row in rows]
    selected=[r for r in selected if r]
    if not 3<=len(selected)<=120:
        return []
    x0,_,x1,_=box
    votes=defaultdict(int)
    for row in selected:
        for a,b in zip(row,row[1:]):
            if b['x0']-a['x1']>=8:
                for x in range(math.ceil(a['x1']+1),int(b['x0'])):
                    votes[x]+=1
    good=sorted(x for x,n in votes.items() if n>=max(2,len(selected)*.38) and x0+12<x<x1-12)
    groups=[]
    for x in good:
        if not groups or x>groups[-1][-1]+1:
            groups.append([])
        groups[-1].append(x)
    gaps=[]
    for group in groups:
        if len(group)<3:
            continue
        best=max(votes[x] for x in group)
        xs=[x for x in group if votes[x]==best]
        x=statistics.median(xs)
        if not gaps or x-gaps[-1]>18:
            gaps.append(x)
    if not 1<=len(gaps)<=15:
        return []
    data=[]
    for row in selected:
        cells=[[] for _ in range(len(gaps)+1)]
        for word in row:
            cells[sum(_center(word)>x for x in gaps)].append(word)
        data.append([_line(cell) for cell in cells])
    return data


def _tables(page,rows):
    seen=[]
    if len(page.edges)<=1800:
        for item in page.find_tables():
            if not 2<=len(item.rows)<=120:
                continue
            data=item.extract(x_tolerance=1.5,y_tolerance=3)
            if not data or not 2<=len(data[0])<=16 or not any(any(row) for row in data):
                continue
            seen.append(item.bbox)
            yield item.bbox,[[v or '' for v in row] for row in data],'网格线'
    # Horizontal rules (common three-line research tables) need not intersect vertical rules.
    lines=defaultdict(list)
    for edge in page.edges[:3000]:
        if edge['orientation']=='h' and edge['x1']-edge['x0']>=page.width*.22:
            lines[round(edge['x0']/4),round(edge['x1']/4)].append(edge)
    for group in lines.values():
        if len(group)<3:
            continue
        clusters=[]
        for item in sorted(group,key=lambda e:e['top']):
            if not clusters or item['top']-clusters[-1][-1]['top']>190:
                clusters.append([])
            clusters[-1].append(item)
        for cluster in clusters:
            if len(cluster)<3:
                continue
            box=_bbox(cluster)
            if box[3]-box[1]<22 or any(_inside(box,b) for b in seen):
                continue
            data=_open_grid(rows,box)
            if data:
                seen.append(box)
                yield box,data,'横线与列间距推断'


def extract_layout(raw,number):
    import pdfplumber
    import pypdfium2 as pdfium
    regions,ordered,notes=[],[],[]
    with pdfplumber.open(BytesIO(raw),pages=[number]) as doc:
        page=doc.pages[0]
        if len(page.chars)>70000 or len(page.lines)+len(page.curves)+len(page.rects)>50000:
            raise ValueError('页面对象过多')
        width,height=float(page.width),float(page.height)
        if not 8<width<20000 or not 8<height<20000:
            raise ValueError('页面尺寸异常')
        ox,oy=page.bbox[:2]
        words=page.extract_words(x_tolerance=1.5,y_tolerance=3,return_chars=True)
        rows=_rows(words)
        divider=_split(rows,width)
        tables=list(_tables(page,rows))
        boxes=[t[0] for t in tables]
        captions=[]
        for column,row in _ordered(rows,divider):
            text=_line(row)
            box=_bbox(row)
            if not text:
                continue
            ordered.append({'column':column,'text':text,'bbox':box})
            if CAPTION.search(text):
                captions.append((box,text))
                continue
            if any(_inside(box,b) for b in boxes):
                continue
            # Avoid sending whole prose lines with one inline symbol to a formula-only model.
            if (MATH.search(text) and (len(text)<=105 or re.search(r'\(\d+\)$',text))
                    and len(re.findall(r'\b[A-Za-z]{3,}\b',text))<7):
                if len(regions)<100:
                    regions.append(_formula(page,row,box,text))
                elif not notes:
                    notes.append('公式候选过多，仅分析前 100 个。')
        for box,data,method in tables:
            regions.append({'kind':'table','cells':data,'text':'\n'.join('\t'.join(r) for r in data),
                            'bbox':box,'method':method})
        for img in page.images:
            if img['width']<16 or img['height']<16:
                continue
            box=_bbox([img])
            if any(r['kind']=='image' and r['bbox']==box for r in regions):
                continue
            regions.append({'kind':'image','bbox':box,'text':'','method':'PDF 内嵌图像'})
        for box,caption in captions:
            is_table=bool(re.match(r'^(?:table|表)',caption,re.I))
            kind='table' if is_table else 'image'
            def distance(r):
                b=r['bbox']
                return abs((b[1]-box[3]) if is_table else (box[1]-b[3]))
            aligned=[r for r in regions if r['kind']==kind and distance(r)<72
                     and r['bbox'][0]<box[2] and r['bbox'][2]>box[0]]
            if aligned:
                for region in aligned:
                    if not region.get('caption'):
                        region['caption']=caption
            elif not is_table:
                vectors=[obj for obj in (page.curves+page.rects+page.lines) if 0<=box[1]-obj['bottom']<=215
                         and obj['top']>=box[1]-230 and obj['x1']>box[0]-12 and obj['x0']<box[2]+12]
                if len(vectors)>=4:
                    regions.append({'kind':'image','bbox':_bbox(vectors),'caption':caption,'text':'','method':'图注邻近矢量区域推断'})
                    continue
                regions.append({'kind':'caption','bbox':box,'text':caption,'method':'未定位到独立图片'})
            else:
                regions.append({'kind':'caption','bbox':box,'text':caption,'method':'未还原表格，请对照原页'})
        # A narrow standalone raster can be a formula, but never label an entire
        # scan, captioned figure or arbitrary page image as recognized math.
        for region in list(regions):
            if region['kind']!='image' or region.get('caption'):
                continue
            x,y,right,bottom=region['bbox']
            if 16<=bottom-y<=min(90,height*.15) and right-x>=4*(bottom-y):
                regions.append({'kind':'formula','bbox':region['bbox'],'text':'','fractions':[],
                                'method':'横向图片候选，未确认是公式','latex':'','latexSource':'none',
                                'ocrNote':'无可用字形，未启用专业公式 OCR。'})
        for obj in regions+ordered:
            x,y,x1,y1=obj['bbox']
            obj['bbox']=[round(max(0,min(v,cap)),2) for v,cap in zip((x-ox,y-oy,x1-ox,y1-oy),(width,height,width,height))]
        regions.sort(key=lambda r:(r['bbox'][1],r['bbox'][0]))
        if len(regions)>100:
            notes.append('候选区域超过 100 个，仅显示前 100 个。')
        if not words:
            notes.append('未读到文本层，整页扫描件无法自动定位公式或表格。请核对原图及已有 OCR 正文。')
        if any('(cid:' in row['text'] for row in ordered):
            notes.append('部分字体缺少字符映射，请以原图为准。')
    pdf=pdfium.PdfDocument(raw)
    try:
        handle=pdf[number-1]
        try:
            image=handle.render(scale=min(2.6,1850/max(width,height)))
            try:
                stream=BytesIO()
                image.to_pil().convert('RGB').save(stream,format='JPEG',quality=91)
            finally:
                image.close()
        finally:
            handle.close()
    finally:
        pdf.close()
    return {'page':number,'width':width,'height':height,'columns':2 if divider else 1,
            'regions':regions[:100],'lines':ordered,'notes':notes,
            'preview':'data:image/jpeg;base64,'+base64.b64encode(stream.getvalue()).decode('ascii')}


def worker():
    """No paper text or model settings in command arguments. No project imports."""
    try:
        data=json.loads(sys.stdin.buffer.read(32768))
        raw=Path(data['path']).read_bytes()
        if len(raw)>100*1024*1024 or hashlib.sha256(raw).hexdigest()!=data['digest']:
            raise ValueError('原文件校验失败')
        result={'ok':True,'layout':extract_layout(raw,data['page'])}
    except ImportError:
        result={'ok':False,'msg':'未安装版面依赖，请检查 pdfplumber、pypdfium2 和 Pillow'}
    except Exception as exc:
        result={'ok':False,'msg':'此页版面无法解析，请对照原 PDF（'+type(exc).__name__+'）'}
    sys.stdout.buffer.write(json.dumps(result,ensure_ascii=False,allow_nan=False).encode('utf-8'))


def inspect_page(path,digest,number,cancel,timeout=45):
    command=[sys.executable]
    if getattr(sys,'frozen',False):
        command.append('--research-layout-worker')
    else:
        command.extend(['-I','-B','-X','utf8',str(Path(__file__).resolve())])
    if cancel.is_set():
        raise ValueError('解析已取消')
    env={k:v for k,v in os.environ.items() if k.upper() in ('PATH','SYSTEMROOT','WINDIR','TEMP','TMP','SYSTEMDRIVE',
        'USERPROFILE','LOCALAPPDATA','APPDATA','PROGRAMFILES','PROGRAMFILES(X86)','PROGRAMDATA') or k.startswith('_PYI_')}
    env['HARNESS_ENV_FILE']=os.devnull
    with tempfile.TemporaryFile() as output:
        proc=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=output,stderr=subprocess.DEVNULL,
                              env=env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        try:
            deadline=time.monotonic()+timeout
            proc.stdin.write(json.dumps({'path':str(path),'page':number,'digest':digest}).encode())
            proc.stdin.close()
            while proc.poll() is None:
                if cancel.wait(.05):
                    raise ValueError('解析已取消')
                if time.monotonic()>=deadline:
                    raise ValueError('单页版面解析超时，已停止本机解析进程')
            output.seek(0)
            raw=output.read(MAX_OUTPUT+1)
            if proc.returncode or not raw or len(raw)>MAX_OUTPUT:
                raise ValueError('版面解析进程异常或页面过于复杂，请对照原 PDF')
            result=json.loads(raw)
            if not result['ok']:
                raise ValueError(result['msg'])
            layout=result['layout']
            formulas.apply_ocr(layout,cancel,deadline-time.monotonic())
            return layout
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
            proc.stdin.close()


if __name__=='__main__':
    worker()
