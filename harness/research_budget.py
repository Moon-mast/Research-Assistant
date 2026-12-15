"""Bound model input sizes and count calls across map/reduce stages."""
import copy
from . import research_checkpoint as checkpoint
import json

MAX_PAPERS=30
MAX_REQUESTS=2048


def clip_utf8(text,limit):
    return text.encode('utf-8')[:limit].decode('utf-8',errors='ignore')


def segments(text,limit=1000):
    current=[];size=0
    for char in text:
        width=len(char.encode('utf-8'))
        if current and size+width>limit:yield ''.join(current);current=[];size=0
        current.append(char);size+=width
    if current:yield ''.join(current)


def pack_rows(rows,limit=5000,*,splitter=segments):
    batches=[];current=[];size=2
    for original in rows:
        text=original['text']
        # Preserve every character in separate evidence-bearing segments.
        for part in splitter(text):
            row={k:original[k] for k in ('paper_id','id','page')}
            row.update(paper_title=clip_utf8(original.get('paper_title',''),120),text=part)
            for field in ('year','published','kind'):
                if field in original:row[field]=original[field]
            if original.get('finding'):row['finding']=clip_utf8(original['finding'],240)
            encoded=len(json.dumps(row,ensure_ascii=False).encode('utf-8'))+2
            if encoded+2>limit:raise ValueError('单条证据超过模型输入预算，请缩短任务要求')
            if current and size+encoded>limit:batches.append(current);current=[];size=2
            current.append(row);size+=encoded
    if current:batches.append(current)
    return batches


def merge_reports(reports,title=None):
    result={'title':title or reports[0]['title'],'sections':[],'citations':[],'rejected':0}
    for source in reports:
        report=copy.deepcopy(source);mapping={}
        for citation in report['citations']:
            new='S'+str(len(result['citations'])+1);mapping[citation['ref']]=new;citation['ref']=new;result['citations'].append(citation)
        for section in report['sections']:
            for paragraph in section['paragraphs']:paragraph['refs']=[mapping[r] for r in paragraph['refs']]
            if section.get('table'):
                for row in section['table']['rows']:row['refs']=[mapping[r] for r in row['refs']]
            result['sections'].append(section)
        result['rejected']+=report.get('rejected',0)
    return result


def report_rows(report,one=False):
    rows=[];seen=set()
    for section in report['sections']:
        for paragraph in section['paragraphs']:
            for citation in report['citations']:
                if citation['ref'] not in paragraph['refs']:continue
                key=(citation['paper_id'],citation['block_id'],citation['quote'])
                if key in seen:continue
                seen.add(key)
                rows.append({'paper_id':citation['paper_id'],'paper_title':citation['title'],'id':citation['block_id'],
                    'page':citation['page'],'text':clip_utf8(citation['quote'],300),'finding':clip_utf8(paragraph['text'],150)})
                if one:return rows
        if not rows and section.get('table'):
            for citation in report['citations'][:1 if one else 4]:
                rows.append({'paper_id':citation['paper_id'],'paper_title':citation['title'],'id':citation['block_id'],
                    'page':citation['page'],'text':clip_utf8(citation['quote'],300),'finding':'；'.join(section['table']['columns'])})
    return rows


class ResearchBudgetMixin:
    def _research_prompt_limit(self):
        cfg=self.config
        limit=4500 if cfg and cfg.model=='paper-assistant-1.5b' else 9000
        budget=getattr(cfg,'context_budget_tokens',0)
        if budget:limit=min(limit,max(1500,budget-2600))
        return limit

    def _research_call(self,prompt,job):
        if job['cancel'].is_set():raise ValueError('任务已取消')
        if len(prompt.encode('utf-8'))>self._research_prompt_limit():raise ValueError('请求超过当前模型的保守输入预算，请缩短任务要求')
        from .structured_output import reserve_request,structured_scope
        reserve_request(job)
        kind='audit' if prompt.startswith('核对候选方向是否') else 'report'
        with structured_scope(job,kind):return self._paper_json(prompt)

    def _research_reduce(self,reports,sources,job,instructions,creative=False):
        from .research_core import validate_report
        from .research_workspace import SCHEMA
        prefix=instructions+'\n'+SCHEMA+'\n把 finding 当作局部摘要，事实必须引用 text 中原始证据。只保留主要结论，不超过三段，每段200字。\n资料：'
        limit=self._research_prompt_limit()-len(prefix.encode('utf-8'))-100
        for level in range(16):
            rows=[row for report in reports for row in report_rows(report,one=True)]
            if not rows:raise ValueError('分层综合没有可核验的原文证据')
            batches=pack_rows(rows,limit)
            next_reports=[]
            for index,batch in enumerate(batches,1):
                job['progress']=f'分层综合 {level+1} · {index}/{len(batches)}'
                prompt = prefix+json.dumps(batch,ensure_ascii=False)
                checked = checkpoint.load_part(job, 'reduce', prompt)
                if checked is None:
                    checked = validate_report(self._research_call(prompt,job),sources,creative)
                    checkpoint.save_part(job, 'reduce', prompt, checked)
                if not checked['sections']:raise ValueError('综合结果没有有效原文证据')
                next_reports.append(checked)
            if len(next_reports)==1:return next_reports[0]
            if len(next_reports)>=len(reports):raise ValueError('模型压缩未能减少材料，请缩小任务范围或改用更大上下文模型')
            reports=next_reports
        raise ValueError('综合层数超过上限，请缩小范围')
