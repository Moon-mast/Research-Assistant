"""Bounded JSON generation, explicit capability fallback and task-wide accounting."""
from contextlib import contextmanager
from contextvars import ContextVar
import json
import threading

REQUEST_CONTEXT=ContextVar('paper_json_context',default=None)
PIPELINE_BUDGET=ContextVar('research_pipeline_budget',default=None)
_LOCK=threading.RLock()
_UNSUPPORTED=set()


class StructuredOutputError(ValueError):pass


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
        job['model_requests']=count+1;budget['used']+=1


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
    message=str(detail.get('message','')).lower();param=str(detail.get('param',''))
    return ('response_format' in message or param.startswith('response_format')) and any(
        term in message for term in ('not support','unsupported','unknown','unrecognized','not allowed','not permitted','extra inputs','不支持','未知'))


def generate_json(client,cfg,prompt,system,completion,wire):
    from .client import ModelOutputTruncated,ModelConnectionError,PartialStreamError,connection_error_message
    ctx=REQUEST_CONTEXT.get();job,kind=ctx if ctx else (None,None)
    location=job.get('progress','当前分块') if job else '当前分块'
    key=(cfg.base_url.rstrip('/'),cfg.model)
    with _LOCK:mode=key not in _UNSUPPORTED
    attempts=0;recovered=False;reason='';transport_stream=False
    def before():
        nonlocal attempts
        if attempts>=3:raise StructuredOutputError('当前分块已达到 3 次请求保护上限')
        if job is not None:
            if job['cancel'].is_set():raise StructuredOutputError('任务已取消，未发送后续请求')
            # The caller reserved the initial request; every subsequent wire attempt is charged here.
            if attempts:reserve_request(job)
        attempts+=1
    try:
        while True:
            instructions=system+'只输出一个严格 JSON 对象。字段名和字符串使用英文双引号，不用单引号、尾逗号、注释或代码围栏。结构示例：{"title":"示例","sections":[]}。按用户指定结构填写真实资料，不照抄示例内容。'
            if reason:
                instructions+='上次当前分块的输出未通过检查：'+reason+'。请根据同一份资料重新生成完整、简洁的 JSON，只保留关键内容；不得编造或更改原文引句。'
            try:
                from urllib.parse import urlsplit
                response=completion(client,messages=[{'role':'system','content':instructions},{'role':'user','content':prompt}],tools=[],model=cfg.model,temperature=None,
                    wire_extra=wire(cfg),retry_max=0 if transport_stream and attempts>=2 else 1,on_delta=(lambda text:None) if transport_stream or urlsplit(cfg.base_url).hostname=='api.deepseek.com' else None,
                    response_format={'type':'json_object'} if mode else None,on_attempt=before)
                choice=response.choices[0]
                if choice.finish_reason=='length':raise ModelOutputTruncated('模型输出达到长度上限')
                if choice.finish_reason not in ('stop',None):
                    raise StructuredOutputError('模型未正常完成（'+str(choice.finish_reason)+'），未提交成果')
                try:return validate_shape(strict_json(choice.message.content or ''),kind)
                except json.JSONDecodeError as exc:
                    reason=f'JSON 格式错误，第 {exc.lineno} 行第 {exc.colno} 列（字符 {exc.pos}）'
                except StructuredOutputError as exc:reason=str(exc)
            except ModelOutputTruncated:
                reason='输出被长度上限截断，请缩短字段内容；保留必要证据和完整结构'
            except (ModelConnectionError,PartialStreamError):
                # JSON is buffered privately; no user-visible answer/tool effects have been emitted.
                # Keep the same provider/key and the existing three-wire-request budget.
                if attempts>=3:raise
                transport_stream=True
                if job is not None:
                    job['transport_recoveries']=job.get('transport_recoveries',0)+1
                    job['progress']=location+' · 连接中断，改用缓冲流式恢复当前分块'
                    if job['cancel'].wait(1):raise StructuredOutputError('任务已取消，未发送恢复请求')
                continue
            except Exception as exc:
                if 'upstream response stream ended before completion' in str(exc).lower():
                    if attempts>=3:
                        raise ModelConnectionError(connection_error_message(exc,cfg.base_url,cfg.api_key)) from exc
                    transport_stream=True
                    if job is not None:
                        job['transport_recoveries']=job.get('transport_recoveries',0)+1
                        job['progress']=location+' · 上游流式响应中断，恢复当前分块'
                        if job['cancel'].wait(1):raise StructuredOutputError('任务已取消，未发送恢复请求')
                    continue
                if mode and unsupported_format(exc):
                    with _LOCK:_UNSUPPORTED.add(key)
                    mode=False
                    if job is not None:job['structured_fallbacks']=job.get('structured_fallbacks',0)+1
                    continue
                raise
            if recovered:raise StructuredOutputError(reason+'；一次恢复仍未通过。请缩小页码范围或换模型，已完成成果保留')
            recovered=True
            if job is not None:
                job['format_recoveries']=job.get('format_recoveries',0)+1
                job['progress']=location+' · 当前分块格式恢复 1/1'
    except StructuredOutputError as exc:
        raise StructuredOutputError('【'+location+'】'+str(exc)) from exc
    finally:
        if job is not None:job['progress']=location
