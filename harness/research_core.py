"""Source selection and validation for the native research workspace."""
from __future__ import annotations
import collections
import math
import re
import copy
from .paper_workspace import normalized, validate_evidence

MAX_RESEARCH_CHUNKS = 1024

WORKFLOWS = {
    "summary": ("阅读与总结", "分块梳理论文的问题、方法、实验、结论和局限。事实结论必须附原文证据。"),
    "parse": ("结构解析", "提取标题、作者、章节、参数、参考文献和附录线索。未提供或无法解析的字段明确标为未知，不能把文本提取当作精确表格或公式识别。"),
    "qa": ("论文问答", "只根据检索片段回答问题，数值必须核对原文。没有证据就说明当前检索未找到，不得断言全文没有提到。"),
    "compare": ("多篇对比", "以表格比较选中论文的方法、假设和实验条件。比较结论至少包含两篇的证据；条件不同不能直接声称优劣或矛盾。"),
    "translate": ("中英翻译", "逐段翻译，保留原文对应关系；代码和带分隔符的公式原样保留，术语保持一致。"),
    "review": ("文献综述", "梳理所选文献的主题、方法演进、证据差异和局限。仅引用所选来源，不把库内中心性等同领域权威。"),
    "ideas": ("未来方向", "基于文献局限提出待验证的研究方向，写出依据、可行性和验证方法。不得声称已经排除所有最新研究；建议标为 proposal。"),
    "outline": ("写作框架", "围绕用户 idea 给出研究论文框架，未实施的实验和预期结果必须标为 proposal，不能编造引用、实验数据、作者或 DOI。"),
    "diagram": ("方法与架构", "解释方法模块和数据流，可提供 Mermaid/DOT/TikZ 代码文本，但不能声称代码已经执行或图已经编译。事实连线附证据。"),
}


def migrate_retired_skill_state(state):
    """Replace machine-injected retired instructions without altering user messages."""
    from .skills import catalog_block
    state=copy.deepcopy(state);changes={}
    for value in state.get('_extra_system',[]):
        if not isinstance(value,str):continue
        if value.startswith('【已预载技能') and ('【技能：research-assistant】' in value or '【已预载技能：research-assistant】' in value):changes[value]=''
        elif value.startswith('本机已启用以下技能') and '- research-assistant：' in value:changes[value]=catalog_block()
    state['_extra_system']=[changes.get(value,value) for value in state.get('_extra_system',[]) if changes.get(value,value)]
    for field in ('messages','_archive'):
        for message in state.get(field,[]):
            if not isinstance(message,dict) or not isinstance(message.get('content'),str):continue
            if message.get('role')=='system':
                for old,new in changes.items():message['content']=message['content'].replace(old,new)
            elif message.get('role')=='tool' and '【技能：research-assistant】' in message['content']:
                message['content']='旧科研技能已迁移至侧栏“科研助手”，不再通过 use_skill 加载。'
    return state


def tokens(text):
    text = normalized(text).casefold()
    latin = re.findall(r"[a-z0-9]+(?:[._-][a-z0-9]+)*", text)
    chinese = re.findall(r"[\u4e00-\u9fff]+", text)
    return latin + [s[i:i+2] for s in chinese for i in range(max(1, len(s)-1))]


def retrieve(papers, query, first=1, last=0, limit=12):
    """BM25-style lexical retrieval with guaranteed per-paper candidates."""
    rows = [{"paper_id": p["id"], "paper_title": p["title"], **b} for p in papers for b in p["blocks"]
            if first <= b["page"] and (not last or b["page"] <= last)]
    query_tokens = set(tokens(query))
    frequencies = [collections.Counter(tokens(row["text"])) for row in rows]
    average = sum(sum(f.values()) for f in frequencies)/max(1,len(rows)) or 1
    document_freq = collections.Counter(t for f in frequencies for t in query_tokens if t in f)
    for row, freq in zip(rows, frequencies):
        size=sum(freq.values());score=0
        for token in query_tokens:
            count=freq[token]
            if count:
                idf=math.log(1+(len(rows)-document_freq[token]+.5)/(document_freq[token]+.5))
                score+=idf*count*2.2/(count+1.2*(.25+.75*size/average))
        row["score"]=score
    ranked=sorted(rows,key=lambda r:r['score'],reverse=True)
    selected=[]
    for p in papers:
        candidate=next((r for r in ranked if r['paper_id']==p['id']),None)
        if candidate:selected.append(candidate)
    for row in ranked:
        if len(selected)>=limit:break
        if row not in selected:selected.append(row)
    return selected, len(rows)


def make_chunks(papers, first=1, last=0, translate=False):
    chunks=[];current=[];size=0
    for p in papers:
        for block in p['blocks']:
            if block['page']<first or (last and block['page']>last):continue
            parts=[block['text'][i:i+1000] for i in range(0,len(block['text']),1000)] if translate else [block['text']]
            for part in parts:
                if not part.strip():continue
                row={"paper_id":p['id'],"paper_title":p['title'],**block,"text":part}
                if current and size+len(part)>6000:chunks.append(current);current=[];size=0
                current.append(row);size+=len(part)
    if current:chunks.append(current)
    if not chunks:raise ValueError('所选页码没有可提取的文本')
    if len(chunks)>MAX_RESEARCH_CHUNKS:raise ValueError(f'本次需要 {len(chunks)} 个模型分块请求，超过 {MAX_RESEARCH_CHUNKS} 块上限；请选择更小页码范围后分批处理，不会静默截断')
    return chunks


def validate_report(payload, sources, creative=False, compare=False):
    if not isinstance(payload,dict):raise ValueError('成果必须为 JSON 对象')
    block_map={(s['paper_id'],s['id']):s for s in sources}
    citation_map={};citations=[];rejected=0;sections=[]
    def evidence(raw):
        refs=[]
        for e in raw if isinstance(raw,list) else []:
            if not isinstance(e,dict):continue
            block=block_map.get((e.get('paper_id'),e.get('block_id')))
            if not block:continue
            checked=validate_evidence([e],{block['id']:block})
            for valid in checked:
                key=(block['paper_id'],valid['block_id'],valid['quote'])
                if key not in citation_map:
                    ref='S'+str(len(citations)+1);citation_map[key]=ref
                    citations.append({'ref':ref,'paper_id':block['paper_id'],'title':block['paper_title'],**valid,**({'url':block['url']} if block.get('url') else {})})
                if citation_map[key] not in refs:refs.append(citation_map[key])
        return refs
    for section in payload.get('sections',[])[:40]:
        if not isinstance(section,dict):continue
        paragraphs=[]
        for paragraph in section.get('paragraphs',[])[:80]:
            if not isinstance(paragraph,dict):continue
            content=str(paragraph.get('text','')).strip()
            refs=evidence(paragraph.get('evidence',[]))
            proposal=creative and paragraph.get('origin')=='proposal'
            if not content or len(content)>12000 or (not refs and not proposal):rejected+=1;continue
            paragraphs.append({'text':content,'refs':refs,'proposal':proposal})
        table=section.get('table');saved_table=None
        if isinstance(table,dict) and isinstance(table.get('columns'),list) and 1<=len(table['columns'])<=6:
            columns=[str(c)[:120] for c in table['columns']];rows=[]
            for row in table.get('rows',[])[:80]:
                if not isinstance(row,dict) or not isinstance(row.get('cells'),list) or len(row['cells'])!=len(columns):rejected+=1;continue
                refs=evidence(row.get('evidence',[]))
                if not refs or (compare and len({c['paper_id'] for c in citations if c['ref'] in refs})<2):rejected+=1;continue
                rows.append({'cells':[str(c)[:2500] for c in row['cells']],'refs':refs})
            if rows:saved_table={'columns':columns,'rows':rows}
        code=section.get('code')
        code=str(code)[:12000] if creative and isinstance(code,str) else ''
        if paragraphs or saved_table or code:sections.append({'heading':str(section.get('heading','正文'))[:120],'paragraphs':paragraphs,'table':saved_table,'code':code})
    if not sections:raise ValueError('模型没有生成可核对证据的成果；无依据内容已拒绝，请调整问题或模型')
    used={ref for s in sections for p in s['paragraphs'] for ref in p['refs']}
    used.update(ref for s in sections if s['table'] for row in s['table']['rows'] for ref in row['refs'])
    return {'title':str(payload.get('title','科研成果'))[:150], 'sections':sections,'citations':[c for c in citations if c['ref'] in used], 'rejected':rejected}


def citation_graph(papers):
    from .research_graph import citation_network
    return citation_network(papers)
