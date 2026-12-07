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


def extraction(blocks):
    evidence=[{'block_id':b['id'],'quote':b['text'].strip()} for b in blocks]
    return {'nodes':[{'id':'method','kind':'method','label':'GraphWidget 方法','description':'用图结构辅助理解文档。','evidence':evidence[:1]},
                     {'id':'result','kind':'result','label':'理解效果实验','description':'论文报告了理解效果实验。','evidence':evidence[-1:]}],
            'edges':[{'source':'method','target':'result','relation':'evaluates','level':'explicit','description':'方法接受实验评估。','evidence':evidence[-1:]}]}


def model_answer(prompt, system=''):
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
