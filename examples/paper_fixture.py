"""Small, source-grounded PDF/model fixture shared by paper acceptance checks."""
import json
from pathlib import Path


def create_pdf(path, suffix=""):
    from pypdf import PdfWriter
    from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject
    writer = PdfWriter()
    sentences = ["We propose GraphWidget to improve document comprehension.",
                 "Our experiment reports better comprehension on Dataset A."]
    for sentence in sentences:
        sentence+=suffix
        page = writer.add_blank_page(width=420, height=594)
        font = DictionaryObject({NameObject('/Type'):NameObject('/Font'), NameObject('/Subtype'):NameObject('/Type1'), NameObject('/BaseFont'):NameObject('/Helvetica')})
        page[NameObject('/Resources')] = DictionaryObject({NameObject('/Font'):DictionaryObject({NameObject('/F1'):writer._add_object(font)})})
        stream = DecodedStreamObject();stream.set_data(('BT /F1 12 Tf 30 540 Td ('+sentence+') Tj ET').encode())
        page[NameObject('/Contents')] = writer._add_object(stream)
    with Path(path).open('wb') as file:writer.write(file)


def create_layout_pdf(path):
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.lib.utils import ImageReader
    from PIL import Image, ImageDraw
    canvas=Canvas(str(path),pagesize=(600,780))
    canvas.setFont('Helvetica-Bold',17)
    canvas.drawCentredString(300,738,'Experiment Results and Figures')
    canvas.setFont('Helvetica',11)
    for i in range(12):
        canvas.drawString(40,700-i*15,f'Left column {i+1} contains the methods.')
        canvas.drawString(318,700-i*15,f'Right column {i+1} contains the results.')
    canvas.drawString(42,502,'E = m c^2')
    canvas.drawString(40,467,'Table 1: Model comparison.')
    for x in (40,170,290):canvas.line(x,370,x,458)
    for y in (370,400,430,458):canvas.line(40,y,290,y)
    for i,row in enumerate([('Model','Score'),('Baseline','82.0%'),('FieldLens','91.5%')]):
        for x,value in zip((52,180),row):canvas.drawString(x,439-i*30,value)
    picture=Image.new('RGB',(360,180),'white')
    draw=ImageDraw.Draw(picture)
    draw.rectangle([10,10,349,169],outline='#76808a',width=2)
    draw.line([(10,158),(100,115),(190,130),(270,72),(349,22)],fill='#1f758e',width=5)
    canvas.drawImage(ImageReader(picture),325,362,width=220,height=110)
    canvas.drawString(325,343,'Figure 1: Observed learning curve.')
    canvas.showPage()
    canvas.drawString(40,675,'Second page. No regions expected here.')
    canvas.save()


def extraction(blocks):
    evidence=[{'block_id':b['id'],'quote':b['text'].strip()} for b in blocks]
    return {'nodes':[{'id':'method','kind':'method','label':'GraphWidget 方法','description':'用图结构辅助理解文档。','evidence':evidence[:1]},
                     {'id':'result','kind':'result','label':'理解效果实验','description':'论文报告了理解效果实验。','evidence':evidence[-1:]}],
            'edges':[{'source':'method','target':'result','relation':'evaluates','level':'explicit','description':'方法接受实验评估。','evidence':evidence[-1:]}]}


def model_answer(prompt, system=''):
    if prompt.startswith('学术片段问答'):
        return json.dumps({'answer':'按片段作答。','insufficient':False,'refs':['B1']},ensure_ascii=False)
    if prompt.startswith('学术证据问答'):
        data=json.loads(prompt.split('资料：',1)[1])
        return json.dumps({'answer':'按检索材料作答。','insufficient':False,'evidence':[
            {'paper_id':row['paper_id'],'block_id':row['id'],'quote':row['text'][:200]}
            for row in data['sources'][:2]]},ensure_ascii=False)
    if prompt.startswith('学术陈述核验'):
        data=json.loads(prompt.split('资料：',1)[1])
        row=data['sources'][0]
        return json.dumps({'verdict':'supported','reason':'引句提到该实验。','evidence':[
            {'paper_id':row['paper_id'],'block_id':row['id'],'quote':row['text'][:200]}]},ensure_ascii=False)
    if prompt.startswith('科研协作规划'):
        return json.dumps({'queries':['GraphWidget method']})
    if prompt.startswith('科研协作撰写'):
        data=json.loads(prompt.split('资料：',1)[1])
        source=data['sources'][0]
        return json.dumps({'action':'draft','query':'','claims':[{'text':'GraphWidget 用于文档理解。',
            'evidence':[{'ref':source['ref'],'quote':source['text'][:90]}]}]},ensure_ascii=False)
    if prompt.startswith('科研协作审查'):
        data=json.loads(prompt.split('资料：',1)[1])
        if 'Dataset A' in data['问题'] and 'Dataset A' not in data['原文']:
            return json.dumps({'action':'search','query':'Dataset A', 'feedback':'补充验证实验条件'},ensure_ascii=False)
        return json.dumps({'action':'accept','feedback':'','query':''})
    if prompt.startswith('学术翻译，目标语言'):
        rows=json.loads(prompt.split('资料：',1)[1])
        return json.dumps({'translations':[{**row, 'text': '测试译文 · '+row['text']+(' 定位和滚动测试。'*10 if row['text'].startswith('Paragraph') else '')} for row in rows]},ensure_ascii=False)
    if prompt.startswith('仅根据所选原文用中文作答'):
        data=json.loads(prompt.split('资料：',1)[1])
        if 'question_1' in data:
            return json.dumps({'quote':data['text'].strip(),'insufficient':False,
                               **{f'answer_{i}':'分项回答 '+mark for i,mark in enumerate('甲乙丙丁',1)
                                  if f'question_{i}' in data}},ensure_ascii=False)
        if 'slow fixture' in data['question']:
            __import__('time').sleep(1.8)
        return json.dumps({'answer':'测试回答 · 上下文 '+str(len(data['history']))+' 轮', 'quote':data['text'].strip()[:45],
                           'insufficient':'insufficient fixture' in data['question']},ensure_ascii=False)
    if '输出严格 JSON' in prompt and '"sections"' in prompt:
        sources=json.loads(prompt.split('资料：',1)[1])
        def evidence(source):return {'paper_id':source['paper_id'],'block_id':source['id'],'quote':source['text'][:500]}
        if '每个输入段落恰好输出一个段落' in prompt:
            return json.dumps({'title':'翻译测试成果','sections':[{'heading':'译文','paragraphs':[{'text':'译文：'+source['text']} for source in sources]}]},ensure_ascii=False)
        if '以表格比较' in prompt:
            return json.dumps({'title':'对比测试成果','sections':[{'heading':'方法对比','table':{'columns':['对照维度','观察'],'rows':[{'cells':['方法','按所选证据对比'],'evidence':[evidence(sources[0]),evidence(sources[-1])]}]}}]},ensure_ascii=False)
        return json.dumps({'title':'科研测试成果','sections':[{'heading':'研究方法','paragraphs':[{'text':'本文提出 GraphWidget 帮助理解文档。','evidence':[evidence(source)]} for source in sources[:2]]}]},ensure_ascii=False)
    if '最多4个节点' in prompt:
        return json.dumps(extraction(json.loads(prompt.split('资料：',1)[1])),ensure_ascii=False)
    if '整体总结' in prompt:
        nodes=json.loads(prompt.split('资料：',1)[1])
        return json.dumps({'summary':[{'section':'核心方法','text':'GraphWidget 使用图结构帮助理解文档。','evidence':nodes[0]['evidence']},
                                      {'section':'主要发现','text':'论文报告了实验结果，适用范围需核对。','evidence':nodes[-1]['evidence']}]},ensure_ascii=False)
    if '只依据提供的证据回答' in system:
        return '依据所选节点，论文提出 GraphWidget 辅助文档理解。[E1] 这些证据不足以证明普遍的因果效果。'
    return None
