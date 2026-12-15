"""Bounded JSON generation, explicit capability fallback and task-wide accounting."""
from contextlib import contextmanager
from contextvars import ContextVar
import json
import re
import threading
from urllib.parse import urlsplit

from .model_control import ResearchRequest, StructuredOutputError

REQUEST_CONTEXT=ContextVar('paper_json_context',default=None)
PIPELINE_BUDGET=ContextVar('research_pipeline_budget',default=None)
_LOCK=threading.RLock()
_UNSUPPORTED=set()


def _local_schema(cfg,kind):
    """Constrain small-model contracts on the bundled loopback engine only."""
    if cfg.model!='paper-assistant-1.5b' or urlsplit(cfg.base_url).hostname not in ('127.0.0.1','localhost','::1'):
        return None
    string={'type':'string'}
    if kind=='reader_answer':
        fields={'answer':string,'quote':string,'insufficient':{'type':'boolean'}}
    elif kind in ('reader_parts_2','reader_parts_3','reader_parts_4'):
        fields={f'answer_{i}':string for i in range(1,int(kind[-1])+1)}
        fields.update(quote=string,insufficient={'type':'boolean'})
    elif kind=='qa_refs':
        fields={'answer':string,'refs':{'type':'array','items':string,'maxItems':6},'insufficient':{'type':'boolean'}}
    elif kind=='team_review':
        fields={'action':{'type':'string','enum':['accept','revise','search','insufficient']},
                'feedback':string,'query':string}
    elif kind in ('claim_review','qa_answer'):
        evidence={'paper_id':string,'block_id':string,'quote':string}
        fields=({'verdict':{'type':'string','enum':['supported','conflict','uncertain']},'reason':string}
                if kind=='claim_review' else {'answer':string,'insufficient':{'type':'boolean'}})
        fields['evidence']={'type':'array','items':{'type':'object','properties':evidence,
                            'required':list(evidence),'additionalProperties':False}}
    else:
        return None
    return {'type':'json_schema','json_schema':{'name':kind,'strict':True,'schema':{
        'type':'object','properties':fields,'required':list(fields),'additionalProperties':False}}}


@contextmanager
def structured_scope(job,kind):
    token=REQUEST_CONTEXT.set((job,kind))
    try:yield
    finally:REQUEST_CONTEXT.reset(token)


def reserve_request(job):
    from .research_budget import MAX_REQUESTS
    with _LOCK:
        if job['cancel'].is_set():raise StructuredOutputError('任务已取消，未发送恢复请求')
        count=job.get('model_requests',0)
        budget=job.setdefault('request_budget',{'used':count})
        if max(count,budget['used'])>=MAX_REQUESTS:
            raise StructuredOutputError(f'任务或工作流已达到 {MAX_REQUESTS} 次调用上限，未发送后续请求；已完成成果保留')
        # Publish the reservation only after the durable charge succeeds. Otherwise
        # finish() would persist an unsent request against the shared resume budget.
        used=budget['used']+1
        if job.get('_checkpoint_charge') is not None:
            try:
                job['_checkpoint_charge'](used)
            except Exception:
                raise StructuredOutputError('请求计费检查点写入失败，未发送请求') from None
        job['model_requests']=count+1
        budget['used']=used


def strict_json(text):
    text=text.strip()
    if text.startswith('```') and text.endswith('```'):
        text=text.split('\n',1)[-1].rsplit('```',1)[0]
    def pairs(items):
        result={}
        for key,value in items:
            if key in result:raise StructuredOutputError('JSON 含重复字段')
            result[key]=value
        return result
    def invalid_constant(value):raise StructuredOutputError('JSON 含非法数字常量')
    payload=json.loads(text,object_pairs_hook=pairs,parse_constant=invalid_constant)
    if not isinstance(payload,dict):raise StructuredOutputError('JSON 顶层必须是对象')
    # json.loads accepts overflowing exponents and lone escaped surrogates.
    # Reject both here, while a bounded repair is still possible, not at save time.
    try:
        json.dumps(payload,ensure_ascii=False,allow_nan=False).encode('utf-8')
    except (UnicodeError,ValueError):
        raise StructuredOutputError('JSON 含非法字符或非有限数值') from None
    return payload


def validate_shape(payload,kind):
    """Types only; source quotation and semantic checks remain in their owning workflows."""
    def require(value,type_,name):
        if not isinstance(value,type_):raise StructuredOutputError('JSON 字段结构错误：'+name)
    def objects(value,name):
        require(value,list,name)
        for item in value:require(item,dict,name+'[]')
        return value
    def evidence(value):
        for item in objects(value,'evidence'):
            for key in ('block_id','quote'):require(item.get(key),str,'evidence.'+key)
            if 'paper_id' in item:require(item['paper_id'],str,'evidence.paper_id')
    if kind=='report':
        require(payload.get('title'),str,'title')
        for section in objects(payload.get('sections'),'sections'):
            if 'heading' in section:require(section['heading'],str,'heading')
            for para in objects(section.get('paragraphs',[]),'paragraphs'):
                require(para.get('text'),str,'text');evidence(para.get('evidence',[]))
            table=section.get('table')
            if table is not None:
                require(table,dict,'table');require(table.get('columns'),list,'columns')
                for column in table['columns']:require(column,str,'columns[]')
                for row in objects(table.get('rows',[]),'rows'):
                    require(row.get('cells'),list,'cells');evidence(row.get('evidence',[]))
            if 'code' in section and section['code'] is not None:require(section['code'],str,'code')
    elif kind=='qa_refs':
        require(payload.get('answer'),str,'answer')
        require(payload.get('insufficient'),bool,'insufficient')
        require(payload.get('refs'),list,'refs')
        for ref in payload['refs']:require(ref,str,'refs[]')
    elif kind=='qa_answer':
        require(payload.get('answer'),str,'answer')
        require(payload.get('insufficient'),bool,'insufficient')
        evidence(payload.get('evidence'))
        for item in payload['evidence']:
            require(item.get('paper_id'),str,'evidence.paper_id')
    elif kind=='claim_review':
        if payload.get('verdict') not in ('supported','conflict','uncertain'):
            raise StructuredOutputError('JSON 字段结构错误：verdict')
        require(payload.get('reason'),str,'reason')
        evidence(payload.get('evidence'))
    elif kind=='team_plan':
        require(payload.get('queries'),list,'queries')
        for query in payload['queries']:require(query,str,'queries[]')
    elif kind=='team_write':
        if payload.get('action') not in ('draft','search','insufficient'):
            raise StructuredOutputError('JSON 字段结构错误：action')
        require(payload.get('query',''),str,'query')
        for claim in objects(payload.get('claims',[]),'claims'):
            require(claim.get('text'),str,'claims.text')
            # Small models sometimes emit an exact quote without its label.
            # The team validator requires a unique source in the actual prompt.
            if isinstance(claim.get('evidence'),str):
                claim['evidence']=[claim['evidence']]
            require(claim.get('evidence'),list,'evidence')
            for item in claim['evidence']:
                if isinstance(item,str):
                    continue
                require(item,dict,'evidence[]')
                require(item.get('ref'),str,'ref')
                require(item.get('quote'),str,'quote')
        if payload['action']=='draft' and not payload.get('claims'):
            raise StructuredOutputError('JSON 字段结构错误：缺少陈述')
        if payload['action']=='search':require(payload.get('query'),str,'query')
    elif kind=='team_review':
        if payload.get('action') not in ('accept','revise','search','insufficient'):
            raise StructuredOutputError('JSON 字段结构错误：action')
        require(payload.get('feedback'),str,'feedback')
        if payload['action']=='search':require(payload.get('query'),str,'query')
    elif kind=='reader_answer':
        require(payload.get('insufficient'),bool,'insufficient')
        require(payload.get('answer'),str,'answer')
        require(payload.get('quote'),str,'quote')
    elif kind in ('reader_parts_2','reader_parts_3','reader_parts_4'):
        require(payload.get('insufficient'),bool,'insufficient')
        require(payload.get('quote'),str,'quote')
        for i in range(1,int(kind[-1])+1):
            require(payload.get(f'answer_{i}'),str,f'answer_{i}')
    elif kind=='reader_translation':
        for row in objects(payload.get('translations'),'translations'):
            require(row.get('translation_id'),str,'translation_id')
            require(row.get('text'),str,'text')
    elif kind=='nodes':
        for key in ('nodes','edges'):
            for item in objects(payload.get(key),key):
                fields=('id','kind','label','description') if key=='nodes' else ('source','target','relation')
                for field in fields:require(item.get(field),str,key+'.'+field)
                evidence(item.get('evidence',[]))
    elif kind=='summary':
        for item in objects(payload.get('summary'),'summary'):
            require(item.get('text'),str,'summary.text');evidence(item.get('evidence',[]))
    elif kind=='audit':
        if payload.get('verdict') not in ('already_attempted','not_found','uncertain'):
            raise StructuredOutputError('JSON 字段结构错误：verdict')
        evidence(payload.get('evidence',[]))
    return payload


def unsupported_format(exc):
    if getattr(exc,'status_code',None) not in (400,422):return False
    body=getattr(exc,'body',{})
    if not isinstance(body,dict):return False
    detail=body.get('error',body)
    if not isinstance(detail,dict):return False
    message=str(detail.get('message','')).lower()
    param=detail.get('param')
    # An error about a model or a nested schema field must not permanently
    # disable JSON mode for the entire endpoint/model pair.
    if param and param not in ('response_format','response_format.type'):
        return False
    if not param and not re.search(r'\bresponse_format(?:\.type)?\b(?!\.\w)',message,re.ASCII):
        return False
    return any(term in message for term in (
        'not support','unsupported','unknown','unrecognized','not allowed','not permitted','extra inputs','不支持','未知'))


def generate_json(client,cfg,prompt,system,completion,wire):
    from .client import ModelOutputTruncated, UnsupportedResponseFormat, controlled_completion
    ctx=REQUEST_CONTEXT.get();job,kind=ctx if ctx else (None,None)
    control=ResearchRequest(cfg,job,buffered=True)
    control.stream=urlsplit(cfg.base_url).hostname=='api.deepseek.com'
    key=(cfg.base_url.rstrip('/'),cfg.model)
    with _LOCK:
        mode=key not in _UNSUPPORTED
        schema=_local_schema(cfg,kind) if mode and key+('schema',) not in _UNSUPPORTED else None
    recovered=False;reason=''
    try:
        while True:
            instructions=system+'只输出一个严格 JSON 对象。字段名和字符串使用英文双引号，不用单引号、尾逗号、注释或代码围栏。结构示例：{"title":"示例","sections":[]}。按用户指定结构填写真实资料，不照抄示例内容。'
            if kind and (kind.startswith(('team_','reader_','qa_')) or kind=='claim_review'):
                from .research_agents import ROLES
                instructions=system+ROLES.get(kind,'')+'只按请求的结构输出一个严格 JSON 对象，字符串和字段名用英文双引号，不输出思考过程、代码围栏或注释。'
            if reason:
                instructions+='上次当前分块的输出未通过检查：'+reason+'。请根据同一份资料重新生成完整、简洁的 JSON，只保留关键内容；不得编造或更改原文引句。'
            try:
                response=controlled_completion(client,cfg,control,
                    messages=[{'role':'system','content':instructions},{'role':'user','content':prompt}],
                    completion=completion,wire=wire,on_delta=None,
                    response_format=schema or ({'type':'json_object'} if mode else None))
                control.check('校验 JSON')
                try:
                    payload=validate_shape(strict_json(response.choices[0].message.content),kind)
                except json.JSONDecodeError as exc:
                    reason=f'JSON 格式错误，第 {exc.lineno} 行第 {exc.colno} 列（字符 {exc.pos}）'
                except StructuredOutputError as exc:reason=str(exc)
                except (ValueError,RecursionError):reason='JSON 数值或嵌套层数超限'
                else:
                    control.check()
                    return payload
            except ModelOutputTruncated:
                reason='输出被长度上限截断，请缩短字段内容；保留必要证据和完整结构'
            except UnsupportedResponseFormat:
                with _LOCK:
                    if schema:
                        _UNSUPPORTED.add(key+('schema',))
                        schema=None
                    else:
                        _UNSUPPORTED.add(key)
                        mode=False
                if job is not None:job['structured_fallbacks']=job.get('structured_fallbacks',0)+1
                continue
            control.check('校验 JSON')
            if recovered or not control.can_retry:
                detail='；一次恢复仍未通过' if recovered else ''
                raise control.error(reason+detail+'。请缩小页码范围或换模型')
            recovered=True
            if job is not None:
                job['format_recoveries']=job.get('format_recoveries',0)+1
                job['progress']=control.location+' · 当前分块格式恢复 1/1'
    finally:
        if job is not None:job['progress']=control.location
