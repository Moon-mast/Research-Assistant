"""Source selection and validation for the native research workspace."""
from __future__ import annotations
import collections
import math
import re
import copy
import json
from .paper_workspace import normalized, validate_evidence
from .research_budget import clip_utf8
from .research_graph import END, REF
from .research_identity import STAMP, with_paper_identity

MAX_RESEARCH_CHUNKS = 1024

WORKFLOWS = {
    "summary": ("阅读与总结", "分块梳理论文的问题、方法、实验、结论和局限。事实结论必须附原文证据。"),
    "parse": ("结构解析", "提取标题、作者、章节、参数、参考文献和附录线索。未提供或无法解析的字段明确标为未知，不能把文本提取当作精确表格或公式识别。"),
    "qa": ("论文问答", "只根据检索片段回答问题，数值必须核对原文。没有证据就说明当前检索未找到，不得断言全文没有提到。"),
    "team": ("多智能体协作研究", "按研究问题规划检索、撰写和独立审查，证据不足时可补检或退回修订。"),
    "claim": ("学术事实核验", "写入一条待核验陈述，检查所选原文中支持或反驳它的证据。"),
    "compare": ("多篇对比", "以表格比较选中论文的方法、假设和实验条件。比较结论至少包含两篇的证据；条件不同不能直接声称优劣或矛盾。仅据本批片段作答，相关证据不足时说明缺口，不得用背景或标题推断结果。"),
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


_TOPICS = {
    '方法': 'method methods approach architecture algorithm', '架构': 'architecture layers model',
    '训练': 'training optimizer learning rate', '实验': 'experiments evaluation dataset',
    '结果': 'results performance accuracy', '消融': 'ablation', '局限': 'limitations',
    '注意力': 'attention', '归一化': 'normalization', '损失': 'loss', '推理': 'inference reasoning',
}
_BODY = re.compile(r'(?i)\b(?:methods?|architecture|training|experiments?|evaluation|results?|ablation|limitations?|conclusions?)\b|方法|实验|结论|局限|结果')
_ABSTRACT = re.compile(r'(?im)^\s*(?:abstract\b|摘要)\s*[:：]?')


def _body_parts(paper, first, last):
    # Track section state even before first: a range may start mid-bibliography.
    in_refs = False
    for block in paper['blocks']:
        text = block['text']
        if in_refs:
            end = END.search(text)
            if not end:
                continue
            in_refs = False
            text = text[end.start():]
        ref = REF.search(text)
        if ref:
            end = END.search(text, ref.end())
            in_refs = end is None
            if end and first <= block['page'] and (not last or block['page'] <= last):
                yield block, text[end.start():]
            text = text[:ref.start()]
        if block['page'] < first or (last and block['page'] > last):
            continue
        if block['page'] == 1:
            abstract = _ABSTRACT.search(text)
            if abstract:
                text = text[abstract.end():]
        start = 0
        for stamp in STAMP.finditer(text):
            yield block, text[start:stamp.start()]
            start = stamp.end()
        if text[start:].strip():
            yield block, text[start:]


def _json_size(value):
    return len(json.dumps(value, ensure_ascii=False).encode('utf-8'))


def _passages(text, budget):
    """Contiguous original substrings; account for escaping, not just UTF-8."""
    start = 0
    while start < len(text):
        end = min(start + min(900, budget), len(text))
        while end > start:
            size = _json_size(text[start:end]) - 2
            if size <= budget:
                break
            end = start + (end-start)*budget//size
        if end == start:
            raise ValueError('单条证据超过模型输入预算，请缩短任务要求')
        if end < len(text):
            boundary = max(text.rfind(c, start+(end-start)*2//3, end) for c in (' ', '\n', '。', '；'))
            if boundary >= start:
                end = boundary + 1
        yield text[start:end]
        start = end


def _paper_passages(paper, terms, first, last, row_limit, per_paper):
    title = with_paper_identity(paper)['research_title']
    candidates = []
    for block, text in _body_parts(paper, first, last):
        row = dict(paper_id=paper['id'], paper_title=clip_utf8(title, 120), id=block['id'], page=block['page'], text='')
        budget = row_limit - _json_size(row)
        if budget < 60:
            raise ValueError('双来源证据超过模型输入预算，请缩短任务要求')
        for part in _passages(text, budget):
            if len(normalized(part)) < 5:
                continue
            freq = collections.Counter(tokens(part))
            hits = terms.intersection(freq)
            score = sum(1 + math.log(min(4, freq[t])) for t in hits)
            body = block['page'] > 1
            rank = (bool(hits), score * (1 if body else .6), body, bool(_BODY.search(part)), len(part))
            candidates.append((rank, block, {**row, 'text': part}))
    # Prefer distinct blocks among equally relevant excerpts. Keep multiple
    # windows of a long block when they are the only matches.
    ranked = sorted(candidates, key=lambda item: item[0], reverse=True)
    selected, used, seen = [], set(), set()
    for matched in (True, False):
        for distinct in (True, False):
            for rank, block, row in ranked:
                if rank[0] != matched or (distinct and block['id'] in used):
                    continue
                key = normalized(row['text'])
                if key in seen:
                    continue
                selected.append((block, row, matched))
                used.add(block['id'])
                seen.add(key)
                if len(selected) == per_paper:
                    return selected
    return selected


def _evidence_batches(groups, limit, compare):
    # In each round pair the highest-ranked remaining passages. A lone tail
    # reuses a real passage from a different paper, never an arbitrary prefix.
    batches = []
    for depth in range(max(map(len, groups))):
        rows = [group[depth] for group in groups if depth < len(group)]
        if compare and len(rows) % 2:
            # Rotate the extra counterpart instead of overweighting paper one.
            peers = [g for g in groups if g[0]['paper_id'] != rows[-1]['paper_id']]
            peer = peers[depth % len(peers)]
            rows.append(peer[min(depth, len(peer)-1)])
        step = 2 if compare else 1
        for pos in range(0, len(rows), step):
            pair = rows[pos:pos+step]
            additional = [row for row in pair if not batches or row not in batches[-1]]
            if batches and _json_size(batches[-1] + additional) <= limit:
                batches[-1].extend(additional)
            else:
                batches.append(pair)
    # Group by paper, keeping the first and last sources distinct in comparisons.
    for batch in batches:
        batch.sort(key=lambda row: row['paper_id'])
    return batches


def multi_evidence(papers, query, first=1, last=0, *, limit=5000, compare=True, per_paper=4):
    """Return original validation blocks, JSON-budgeted batches, block count and scope."""
    if not str(query).strip() or per_paper < 1:
        raise ValueError('请填写问题或对比维度并选择有效的片段数')
    terms = set(tokens(query)) - {'a', 'an', 'and', 'of', 'the', 'is', 'in', 'to', 'compare', '对比', '比较'}
    for topic, aliases in _TOPICS.items():
        if topic in query:
            terms.update(aliases.split())
    groups, sources, weak, total = [], {}, [], 0
    for paper in {p['id']: p for p in papers}.values():
        total += sum(first <= b['page'] and (not last or b['page'] <= last) for b in paper['blocks'])
        selected = _paper_passages(paper, terms, first, last, (limit-4)//2 if compare else limit-2, per_paper)
        if sum(matched for _, _, matched in selected) < 2:
            reason = '缺少正文' if not selected else '关键词命中少于两段'
            weak.append(f"{paper['title'][:48]}（{reason}）")
        if selected:
            groups.append([row for _, row, _ in selected])
        for block, _, _ in selected:
            sources[paper['id'], block['id']] = {'paper_id':paper['id'], 'paper_title':paper['title'], **block}
    if compare and len(groups) < 2:
        raise ValueError('证据不足：所选范围至少需要两篇有可核验正文的论文')
    if not groups:
        raise ValueError('证据不足：所选范围没有可核验正文')
    chunks = _evidence_batches(groups, limit, compare)
    scope = f'关键词召回，优先正文，每篇最多 {per_paper} 段，已选 {sum(map(len, groups))} 段；不代表全文覆盖。'
    if compare:
        scope += '每批至少两篇，不代表已逐对比较。'
    if weak:
        scope += ' 证据不足，背景片段不能证明问题结论：' + '、'.join(weak)
    return list(sources.values()), chunks, total, scope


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


def prompt_sources(rows):
    """Label passages inside a single prompt. Never send the underlying PDF hash."""
    names={}
    public=[]
    for pos,row in enumerate(rows,1):
        ident=names.setdefault(row['paper_id'],'P'+str(len(names)+1))
        public.append({'paper_id':ident,'id':'B'+str(pos),'page':row['page'],'text':row['text']})
    if len(names)>1:
        for label,row in zip(public,rows):
            label['paper_title']=row.get('paper_title','')
    return public


def validate_report(payload, sources, creative=False, compare=False, *, provided=None, short_ids=False, aligned_translation=False):
    if not isinstance(payload,dict):raise ValueError('成果必须为 JSON 对象')
    block_map={(s['paper_id'],s['id']):s for s in sources}
    labels={(label['paper_id'],label['id']):row for label,row in
            zip(prompt_sources(provided),provided)} if short_ids else None
    citation_map={};citations=[];rejected=0;sections=[]
    def evidence(raw):
        refs=[]
        for e in raw if isinstance(raw,list) else []:
            if not isinstance(e,dict):continue
            if not all(isinstance(e.get(k),str) for k in ('paper_id','block_id','quote')):continue
            if labels is not None:
                source=labels.get((e['paper_id'],e['block_id']))
                if not source or normalized(e['quote']) not in normalized(source['text']):continue
                e={**e,'paper_id':source['paper_id'],'block_id':source['id']}
            block=block_map.get((e.get('paper_id'),e.get('block_id')))
            if not block:continue
            if aligned_translation:
                # These quotes are whole input rows bound by the host. Preserve
                # short headings, superscripts and indentation exactly as read.
                quote=e['quote']
                if (not quote.strip() or len(quote)>1200 or quote not in block['text'] or
                        not any(r['paper_id']==block['paper_id'] and r['id']==block['id'] and r['text']==quote
                                for r in (provided or []))):
                    continue
                checked=[{'block_id':block['id'],'page':block['page'],'quote':quote,'offset':block['text'].index(quote)}]
            else:
                checked=validate_evidence([e],{block['id']:block})
            for valid in checked:
                if not aligned_translation and labels is None and provided is not None and not any(row['paper_id']==block['paper_id'] and row['id']==block['id']
                        and valid['quote'] in normalized(row['text']) for row in provided):
                    continue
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
            if compare and len({c['paper_id'] for c in citations if c['ref'] in refs})<2:
                rejected+=1
                continue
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
