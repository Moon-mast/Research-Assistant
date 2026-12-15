"""Bounded research collaboration. Agents exchange validated artifacts, never tool access."""
from __future__ import annotations

import json

from . import research_checkpoint as checkpoint
from .paper_workspace import normalized
from .research_budget import clip_utf8
from .research_core import validate_report
from .research_retrieval import hybrid_evidence
from .research_translation import glossary
from .research_verification import audit_report

VERSION=3
ROUNDS=3
MAX_NODES=1+2*ROUNDS
ROLES={
    'team_plan':'研究规划员。独立拆解研究问题，只给可检索的主题，不预设答案。',
    'team_write':'证据分析员。仅引用提供的资料。建议或反馈都不是原文依据，缺少支持时补检或停止。',
    'team_review':'独立同行审查员。逐条比较研究问题、结论和引句，尤其检查数值、实验条件、方向及遗漏。不得新增未经支持的事实。',
}


def _json(value):
    return json.dumps(value,ensure_ascii=False,separators=(',',':'))


def _prompt(role,prefix,data):
    body=json.dumps(data,ensure_ascii=False) if role=='team_review' else _json(data)
    return prefix+'\n资料：'+body


def _request(owner,job,role,prefix,data,step):
    prompt=_prompt(role,prefix,data)
    if len(prompt.encode())>owner._research_prompt_limit():
        raise ValueError('协作输入超过模型预算，请缩短问题或选择更小的范围')
    if job['cancel'].is_set():
        raise ValueError('科研协作已取消')
    cached=checkpoint.load_part(job,role,[step,prompt])
    if cached is not None:
        return cached
    result=owner._paper_json_for_job(prompt,job,role)
    if job['cancel'].is_set():
        raise ValueError('科研协作已取消')
    return result


def _remember(job,role,prefix,data,step,value):
    prompt=_prompt(role,prefix,data)
    checkpoint.save_part(job,role,[step,prompt],value,progress=step)


def _evidence(papers,hits,limit):
    """Round-robin papers first. Never silently drop an entire selected paper to fit a request."""
    candidates={p['id']:[] for p in papers}
    for h in hits:
        candidates[h['paper_id']].append(h)
    sources=[]
    available=[rows for rows in candidates.values() if rows]
    if not available:
        return []
    per_source=(limit-2)//len(available)
    if per_source<175:
        raise ValueError('所选论文过多，协作上下文无法为每篇保留证据，请缩小范围')
    for depth in range(8):
        for rows in available:
            if depth>=len(rows):
                continue
            h=rows[depth]
            row={'ref':'E'+str(len(sources)+1),'paper':'P'+str(next(i for i,p in enumerate(papers,1) if p['id']==h['paper_id'])),
                 'page':h['page'],'text':h['quote']}
            if depth==0 and len(_json(row).encode())+1>per_source:
                # Preserve the matching term even when many papers share a small request.
                quote=h['quote']
                focus=h.get('focus',0)
                for size in range(len(quote)-1,0,-1):
                    start=max(0,min(len(quote)-size,focus-size//2))
                    row['text']=quote[start:start+size]
                    if len(_json(row).encode())+1<=per_source:
                        break
            if len(normalized(row['text']))<5 or len(_json([s[0] for s in sources]+[row]).encode())>limit:
                if depth==0:
                    raise ValueError('协作证据无法放入当前模型上下文，请缩小范围')
                continue
            sources.append((row,h))
    return sources


def _validate_draft(payload,packets,papers):
    labels={row['ref']:(row,hit) for row,hit in packets}
    lookup={(p['id'],b['id']):{'paper_id':p['id'],'paper_title':p['title'],**b} for p in papers for b in p['blocks']}
    paragraphs=[]
    if not 1<=len(payload['claims'])<=4:
        raise ValueError('证据分析员需提交 1–4 条有逐字引句的陈述')
    for claim in payload['claims']:
        evidence=[]
        if not claim['text'].strip() or len(claim['text'])>350 or not 1<=len(claim['evidence'])<=3:
            raise ValueError('协作陈述为空、过长或缺少证据')
        for item in claim['evidence']:
            if isinstance(item,str):
                quote=normalized(item)
                found=[(row,hit) for row,hit in packets if quote in normalized(row['text'])]
                if len(found)!=1:
                    raise ValueError('协作引句没有唯一对应的原文片段，未采纳草稿')
                row,hit=found[0]
            else:
                if item['ref'] not in labels:
                    raise ValueError('协作引用了未提供的材料')
                row,hit=labels[item['ref']]
                quote=normalized(item['quote'])
            if not 5<=len(quote)<=300 or quote not in normalized(row['text']):
                raise ValueError('协作引句与检索片段不一致，未采纳草稿')
            evidence.append({'paper_id':hit['paper_id'],'block_id':hit['block_id'],'quote':quote})
        paragraphs.append({'text':claim['text'],'evidence':evidence})
    report=validate_report({'title':'科研协作','sections':[{'heading':'证据结论','paragraphs':paragraphs}]},list(lookup.values()))
    if report['rejected'] or len(report['sections'][0]['paragraphs'])!=len(paragraphs):
        raise ValueError('协作草稿缺少原文支持，未保存')
    return report


def _new_query(value,used):
    if not isinstance(value,str) or not 1<=len(value.strip())<=160:
        raise ValueError('补充检索词为空或过长')
    key=normalized(value).casefold()
    if key in used:
        return ''
    used.add(key)
    return value.strip()


def review_prompt(papers, question, report, flags):
    """Present each original next to its answer. Keep a one-quote review flat."""
    prefix=('科研协作审查。核对原文能否直接支持回答，且回答是否解决了问题。忠实的中文翻译可以接受，'
            '注意数据集、数字和否定词。返回 JSON：action 取 accept（全部正确）、revise（有错误）、'
            'search（缺少相关原文）或 insufficient（无法判断）；feedback 简述依据；'
            'query 仅在 search 时填写新检索词。')
    indices={p['id']:i for i,p in enumerate(papers,1)}
    citations={c['ref']:{'论文':indices[c['paper_id']],'引句':c['quote']} for c in report['citations']}
    claims=report['sections'][0]['paragraphs']
    if len(claims)==1 and len(claims[0]['refs'])==1:
        data={'原文':citations[claims[0]['refs'][0]]['引句'],'问题':question,'回答':claims[0]['text']}
    else:
        data={'问题':question,'逐条核对':[
            {'原文':[citations[r] for r in c['refs']],'回答':c['text']} for c in claims]}
    if flags:
        data['本地复核提醒']=flags
    return prefix,data


class ResearchTeam:
    """A planner, local search specialist, evidence writer and independent reviewer."""
    def __init__(self,owner,job,papers,question,first,last):
        self.owner,self.job=owner,job
        self.papers,self.question=papers,question
        self.first,self.last=first,last
        self.limit=owner._research_prompt_limit()
        self.terms=glossary(owner.store)[0]
        self.queries=set()
        self.hits=[]
        self.trace=[]
        self.index_hits=0
        self.step=0
        self.method=''

    def event(self,role,action,detail):
        self.trace.append({'role':role,'action':action,'detail':detail})
        self.job['agent_trace']=list(self.trace)
        self.job['progress']=role+' · '+detail

    def plan(self):
        self.step+=1
        self.job['progress']='规划员 · 分解研究问题'
        prefix='科研协作规划。请给出 1–3 个用于当前论文库的互补检索问题，每个不超过 160 字。返回 {"queries":["检索问题"]}。'
        data={'question':self.question,'paper_count':len(self.papers)}
        answer=_request(self.owner,self.job,'team_plan',prefix,data,self.step)
        if not 1<=len(answer['queries'])<=3:
            raise ValueError('科研计划需包含 1–3 个检索问题')
        queries=[q for v in answer['queries'] if (q:=_new_query(v,self.queries))]
        _remember(self.job,'team_plan',prefix,data,self.step,answer)
        self.event('规划员','plan',f'拆分为 {len(queries)} 个检索问题')
        return queries

    def search(self,query):
        self.job['progress']='检索员 · 在所选文献和页码内检索'
        result=checkpoint.load_part(self.job,'team-search',query)
        if result is None:
            _,_,_,_,result=hybrid_evidence(self.papers,query,self.first,self.last,limit=2500,compare=False,
                cache=self.owner._retrieval_cache,terms=self.terms,job=self.job,per_paper=4)
            checkpoint.save_part(self.job,'team-search',query,result)
        self.method=result['method']
        self.index_hits+=result['index_hits']
        # Promote new evidence on a feedback search. Do not hide the new findings behind the old draft.
        fresh=[h for h in result['hits'] if h['matched']]
        by_key={}
        for h in fresh+self.hits:
            by_key.setdefault((h['paper_id'],h['block_id'],h['quote']),h)
        self.hits=list(by_key.values())
        self.event('检索员','search',f'{query} · 命中 {len(fresh)} 段')

    def write(self,round_number,feedback):
        self.step+=1
        self.job['progress']=f'证据分析员 · 第 {round_number} 轮'
        prefix=('科研协作撰写。仅以 sources 为依据，给出最多 4 条中文陈述，每条不超过 350 字，逐条引用 1–3 个来源中连续 5–300 字。'
                '若证据缺失，可请求新的具体检索词 search 或声明不足 insufficient；已有原文支持则选 draft。'
                '返回 {"action":"draft","query":"","claims":[{"text":"陈述","evidence":[{"ref":"E1","quote":"逐字引句"}]}]}。'
                '只有 search 需要 query，其他操作请保留空字段。')
        data={'question':self.question,'round':round_number,'feedback':feedback,'sources':[]}
        room=self.limit-len((prefix+'\n资料：'+_json(data)).encode())-10
        packets=_evidence(self.papers,self.hits,room)
        data['sources']=[r for r,_ in packets]
        payload=_request(self.owner,self.job,'team_write',prefix,data,self.step)
        action=payload['action']
        report=_validate_draft(payload,packets,self.papers) if action=='draft' else None
        query=_new_query(payload['query'],self.queries) if action=='search' else ''
        _remember(self.job,'team_write',prefix,data,self.step,payload)
        detail={'draft':'提交带引句的草稿','search':'请求补充检索','insufficient':'选中范围证据不足'}[action]
        self.event('证据分析员',action,f'第 {round_number} 轮 · '+detail)
        return report,query

    def review(self,report,round_number):
        self.step+=1
        self.job['progress']=f'独立审查员 · 第 {round_number} 轮'
        local=audit_report(report,job=self.job)
        claims=report['sections'][0]['paragraphs']
        flags=[f['location']+' '+f['issues'][0] for f in local['findings']]
        prefix,data=review_prompt(self.papers,self.question,report,flags)
        payload=_request(self.owner,self.job,'team_review',prefix,data,self.step)
        action=payload['action']
        feedback=payload['feedback'].strip()
        if len(feedback)>240 or (action=='revise' and not feedback):
            raise ValueError('审查员需返回具体且简短的修正要求')
        query=_new_query(payload['query'],self.queries) if action=='search' else ''
        if flags and action=='accept':
            action='revise'
        _remember(self.job,'team_review',prefix,data,self.step,payload)
        decision={'accept':'同意提交','revise':'要求修订','search':'要求补检','insufficient':'证据不足'}[action]
        self.event('审查员',action,f'第 {round_number} 轮 · {decision} · {len(flags)} 条规则提醒')
        # Give the writer the specific earlier claims, not deliberation or an unrestricted conversation.
        return action,query,{'request':feedback,'checks':flags,'previous':[clip_utf8(p['text'],210) for p in claims]}

    def run(self):
        for query in self.plan():
            self.search(query)
        feedback={}
        accepted=None
        reason='限定轮次内未获得有充分支持且通过审查的结论'
        for number in range(1,ROUNDS+1):
            if not self.hits:
                reason='所选范围内没有可靠匹配'
                break
            draft,query=self.write(number,feedback)
            if draft:
                decision,query,feedback=self.review(draft,number)
                if decision=='accept':
                    accepted=draft
                    break
                if decision=='revise':
                    continue
            if not query:
                reason='现有证据不足或没有新的补检方向'
                break
            if number<ROUNDS:
                self.search(query)
        ok=accepted is not None
        if not ok:
            self.event('协调员','stop',reason+'，未采纳草稿')
        report=accepted or {'sections':[],'citations':[]}
        used={c['paper_id'] for c in report['citations']}
        report.update(title=('协作研究 · ' if ok else '协作核验未通过 · ')+self.question[:72],workflow='team',
            paper_ids=[p['id'] for p in self.papers],team={'status':'accepted' if ok else 'insufficient',
            'trace':self.trace,'steps':self.step,'model':self.owner._connection_config().model},
            retrieval={'method':self.method,'hits':self.hits[:60],'index_hits':self.index_hits},
            scope=[('协作审查通过，仍需人工核实。' if ok else '证据不足，未保存未通过审查的草稿。'+reason+'。'),
                   f'范围为 {len(self.papers)} 篇，第 {self.first} 页至 {self.last or "末页"}，结论引用 {len(used)} 篇。'
                   '只在所选范围检索，不代表全文或领域覆盖。',
                   f'共 {len(self.queries)} 个检索问题，实际模型请求 {self.job["model_requests"]} 次。各角色使用同一已配置模型，独立请求。'])
        with self.owner._lock:
            if self.job['cancel'].is_set():
                return None
            if any(self.owner._paper_record(p['id'])['revision']!=p['revision'] for p in self.papers):
                raise ValueError('论文或图谱已修改，未提交过期结果')
            self.owner._research_save(report)
        return {'report_id':report['id'],'team_status':report['team']['status']}


def preview(owner,ids,question,first_page,last_page):
    if not isinstance(question,str) or not 1<=len(question.strip())<=700:
        raise ValueError('请填写不超过 700 字的研究问题')
    papers,first,last,_=owner._research_inputs('team',ids,question,first_page,last_page)
    blocks=sum(first<=b['page'] and (not last or b['page']<=last) for p in papers for b in p['blocks'])
    if not blocks:
        raise ValueError('所选范围没有可提取的正文')
    model=owner._connection_config().model or '未设置模型'
    coverage=(f'规划、检索、分析与独立审查，最多 {ROUNDS} 轮。只向 {model} 发送问题、候选片段和草稿，'
              f'最多 {MAX_NODES} 次模型请求（不含受控重试），无充分支持时只保留核验记录。')
    return {'ok':True,'coverage':coverage,'requests':MAX_NODES,'requests_upper':MAX_NODES,
            'blocks':blocks,'total_blocks':blocks,'input_bytes_limit':owner._research_prompt_limit()},papers,first,last


def start(owner,ids,question,first_page,last_page,language):
    with owner._lock:
        plan,papers,first,last=preview(owner,ids,question,first_page,last_page)
        if not owner._reader_connection()['ready']:
            raise ValueError('请在模型接入中配置可用模型和密钥')
        def run(job):
            return ResearchTeam(owner,job,papers,question.strip(),first,last).run()
        spec=('report',['team',ids,question,first,last,language],'科研协作 · '+papers[0]['title'],plan['requests'])
        return owner._research_start('team',run,ids,spec)
