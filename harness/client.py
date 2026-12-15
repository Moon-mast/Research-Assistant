"""LLM 客户端封装：基于 openai 官方 SDK，指向任意 OpenAI 兼容的 base_url。

模型调用按端点选择参数协议：DeepSeek 使用 thinking / output_config；
已识别的 OpenAI 推理模型或显式启用模式使用 reasoning_effort；普通模型默认不注入。
- 失败重试按 dsh-llm-retry normal 模式分类：RATE_LIMIT / SERVER / TIMEOUT / TRANSPORT /
  EMPTY_RESPONSE，指数退避 500ms→10s、10% 抖动、默认 5 次；非可重试错误立即抛出。
"""
from __future__ import annotations

import random
import os
import re
import time
from urllib.parse import urlsplit
from urllib.request import getproxies,proxy_bypass

try:
    from openai import OpenAI as _OpenAIClient, DefaultHttpxClient
except Exception:  # openai 未安装时保持可 import（构建 client 时才报错）
    _OpenAIClient = None  # type: ignore[assignment,misc]

from .config import HarnessConfig
from .model_control import ResearchRequest, StructuredOutputError
from .tools import Tool


def build_client(config: HarnessConfig) -> "_OpenAIClient":
    if _OpenAIClient is None:
        raise RuntimeError("未安装 openai 包，请先执行：pip install -r requirements.txt")
    extra = {}
    if urlsplit(config.base_url).hostname in ("localhost", "127.0.0.1", "::1"):
        # 本地模型服务须直连回环地址，避免桌面进程继承代理后被转发并返回 502。
        extra["http_client"] = DefaultHttpxClient(trust_env=False)
    client = _OpenAIClient(
        base_url=config.base_url,
        api_key=config.api_key,
        timeout=config.request_timeout,
        # Application-level retry owns the budget; avoid 3 SDK tries per attempt.
        max_retries=0,
        **extra,
    )
    client._harness_direct_recovery = _can_recover_direct(config.base_url)
    return client


def _can_recover_direct(base_url):
    """Only an official DeepSeek endpoint behind an implicit local system proxy."""
    parsed=urlsplit(str(base_url));host=parsed.hostname or ''
    if parsed.scheme!='https' or host!='api.deepseek.com':return False
    if any(os.environ.get(k) for k in ('HTTPS_PROXY','https_proxy','ALL_PROXY','all_proxy','NO_PROXY','no_proxy')):return False
    try:
        proxy=getproxies().get('https','')
        return bool(proxy and urlsplit(proxy if '://' in proxy else 'http://'+proxy).hostname in ('localhost','127.0.0.1','::1') and not proxy_bypass(host))
    except (OSError,ValueError):return False


class ModelConnectionError(RuntimeError):
    """A redacted, actionable error suitable for desktop task status."""


def connection_error_message(error,base_url='',api_key='',*,include_retention=True):
    host=urlsplit(str(base_url)).hostname or '模型接口'
    chain=[];current=error
    for _ in range(6):
        if current is None or any(current is prior for prior in chain):break
        chain.append(current);current=current.__cause__ or current.__context__
    details=' '.join(type(e).__name__+' '+str(e) for e in chain)
    if api_key:details=details.replace(api_key,'[密钥已隐藏]')
    lower=details.lower()
    if 'illegal header' in lower or 'unicodeencodeerror' in lower:
        reason='请求头格式无效，请重新粘贴完整 API 密钥，检查是否混入换行或不可见字符'
    elif 'upstream response stream ended before completion' in lower:
        reason='模型服务的上游流式响应提前结束，请稍后重试或检查该模型接口可用性'
    elif 'remoteprotocolerror' in lower:
        reason='模型服务或中间代理提前断开连接，请检查该接口可用性，或降低推理强度后重试'
    elif 'proxy' in lower:
        reason='系统代理连接失败，请检查本机代理服务是否可用'
    elif any(word in lower for word in ('ssl','tls','certificate')):
        reason='HTTPS 握手或传输被中断，请检查网络、代理和证书连接后重试'
    elif any(word in lower for word in ('readtimeout','read timeout','request timed out')):
        reason='等待模型响应超时，可缩小本次处理范围或降低推理强度后重试'
    elif 'timeout' in lower or 'timed out' in lower:
        reason='连接模型接口超时，请检查网络或代理后重试'
    elif any(word in lower for word in ('getaddrinfo','name resolution','nodename')):
        reason='无法解析模型接口域名，请检查 API 地址和 DNS'
    elif any(word in lower for word in ('refused','10061')):
        reason='连接被拒绝，请确认模型服务或代理已启动、地址端口正确'
    else:reason='模型接口连接中断，请检查网络或代理后重试'
    types=' → '.join(dict.fromkeys(type(e).__name__ for e in chain))
    return f'{reason}（{host}；{types}）' + ('。论文和已完成成果保留。' if include_retention else '')


def _completion_attempt(client,kwargs,on_delta,direct=False,control=None):
    if direct:
        # Same configured endpoint/key; no mutation of OS or stored proxy settings.
        with client.with_options(http_client=DefaultHttpxClient(trust_env=False),max_retries=0) as recovered:
            return _completion_attempt(recovered,kwargs,on_delta,control=control)
    if control is not None:
        with control.transport(client):
            kwargs['timeout'] = control.check()
            if on_delta is not None:
                return _stream_completion(client,kwargs,on_delta,control)
            return client.chat.completions.create(**kwargs)
    return _stream_completion(client,kwargs,on_delta) if on_delta is not None else client.chat.completions.create(**kwargs)


def build_wire_extra(config: HarnessConfig) -> dict:
    """构造端点对应的推理和输出参数；具体强度选项须由模型支持。"""
    extra: dict = {}
    base = (config.base_url or "").lower()
    host = urlsplit(base).hostname or ""
    is_deepseek = host == "api.deepseek.com" or host.endswith(".deepseek.com")
    thinking = (config.llm_thinking or "auto").lower()
    effort = (config.llm_reasoning_effort or "high").lower()
    if effort not in ("off", "low", "medium", "high", "xhigh", "max"):
        effort = "high"
    if thinking == "disabled" and effort != "off":
        effort = "off"
    if is_deepseek:
        extra["thinking"] = {"type": "disabled" if effort == "off" else "enabled"}
        if effort != "off":
            extra["output_config"] = {"effort": effort}
    elif thinking == "enabled" or config.model.lower().startswith(("o1", "o3", "o4", "gpt-5", "gpt-6")):
        extra["reasoning_effort"] = "none" if effort == "off" else effort
    if config.llm_max_tokens and config.llm_max_tokens > 0:
        extra["max_tokens" if is_deepseek else "max_completion_tokens"] = int(config.llm_max_tokens)
    return extra


def _classify_error(e: Exception) -> str | None:
    """按 dsh-llm-retry 的错误分类；返回 None 表示不可重试。"""
    try:
        import openai as _oa
    except Exception:  # pragma: no cover
        return None
    if isinstance(e, _oa.RateLimitError):
        return "RATE_LIMIT"
    if isinstance(e, _oa.APITimeoutError):
        return "TIMEOUT"
    if isinstance(e, _oa.APIConnectionError):
        return "TRANSPORT"
    if isinstance(e, _oa.InternalServerError):
        return "SERVER"
    if type(e).__name__ in ('ConnectError','ReadError','WriteError','RemoteProtocolError','ProxyError'):
        return 'TRANSPORT'
    if type(e).__name__ in ('ConnectTimeout','ReadTimeout','WriteTimeout','PoolTimeout'):
        return 'TIMEOUT'
    st = getattr(e, "status_code", None)
    if isinstance(st, int) and 500 <= st < 600:
        return "SERVER"
    return None


class _EmptyResponse(Exception):
    """choices 里既无 content 又无 tool_calls（dsh 的 EMPTY_RESPONSE 分类）。"""


def chat_completion(
    client: "_OpenAIClient",
    *,
    messages: list,
    tools: list[Tool],
    model: str,
    temperature: float | None,
    verbose: bool = False,
    wire_extra: dict | None = None,
    retry_max: int = 5,
    backoff_initial_ms: int = 500,
    backoff_max_ms: int = 10000,
    on_delta=None,
    response_format=None,
    on_attempt=None,
    control: ResearchRequest | None = None,
):
    """发起一次 chat.completions 请求，提供 on_delta 时使用流式传输。

    返回 response 对象，由 Agent 负责读取 message / tool_calls。
    可重试：RATE_LIMIT / SERVER(5xx) / TIMEOUT / TRANSPORT / EMPTY_RESPONSE；
    退避指数增长（初始 backoff_initial_ms，封顶 backoff_max_ms）并加 10% 抖动。
    """
    kwargs: dict = {
        "messages": messages,
        "model": model,
    }
    if tools:
        kwargs["tools"] = [t.openai_schema() for t in tools]
        kwargs["tool_choice"] = "auto"
    if temperature is not None:
        kwargs["temperature"] = temperature
    if response_format is not None:
        kwargs["response_format"] = response_format
    if wire_extra:
        # openai 3.x 的 create() 签名严格，未知字段（thinking/output_config 等厂商扩展）
        # 必须走 extra_body 官方透传通道——直接传 kwargs 会 TypeError
        kwargs["extra_body"] = dict(wire_extra)

    # The research wrapper owns all retries, including format fallback and replay.
    if control is not None:
        return _completion_attempt(client, kwargs, on_delta, control.direct, control)

    attempt = 0
    direct_recovery=False
    delay_s = max(backoff_initial_ms, 1) / 1000.0
    cap_s = max(backoff_max_ms, delay_s * 1000) / 1000.0
    while True:
        try:
            if on_attempt is not None:on_attempt()
            resp = _completion_attempt(client,kwargs,on_delta,direct_recovery)
            choices = getattr(resp, "choices", None)
            if not choices:
                raise _EmptyResponse("no choices")
            msg = choices[0].message
            if not (getattr(msg, "content", None) or getattr(msg, "tool_calls", None)):
                raise _EmptyResponse("no content and no tool_calls")
            if verbose:
                print(f"[request] model={model} messages={len(messages)} tools={len(tools)}")
            return resp
        except _EmptyResponse:
            attempt += 1
            if attempt > max(0, retry_max):
                return resp  # 耗尽后交还原（空）响应，由上层按空回答处理，不炸 agent 循环
            pause = min(delay_s, cap_s) * (1 + random.uniform(-0.1, 0.1))
            if verbose:
                print(f"[retry] EMPTY_RESPONSE 第 {attempt}/{retry_max} 次，{pause:.2f}s 后重试")
            time.sleep(pause)
            delay_s = min(delay_s * 2, cap_s)
        except Exception as e:
            if isinstance(e, PartialStreamError):
                if '长度上限' in str(e) or '未收到完成标记' in str(e):raise
                raise PartialStreamError('流式输出中断，未自动重放。'+connection_error_message(e,getattr(client,'base_url',''),getattr(client,'api_key',''))) from e
            kind = _classify_error(e)
            attempt += 1
            if kind is None or attempt > max(0, retry_max):
                if kind in ('TRANSPORT','TIMEOUT'):
                    raise ModelConnectionError(connection_error_message(e,getattr(client,'base_url',''),getattr(client,'api_key',''))) from e
                raise
            if kind=='TRANSPORT' and getattr(client,'_harness_direct_recovery',False):direct_recovery=True
            pause = min(delay_s, cap_s) * (1 + random.uniform(-0.1, 0.1))
            if verbose:
                print(f"[retry] {kind} 第 {attempt}/{retry_max} 次，{pause:.2f}s 后重试")
            time.sleep(pause)
            delay_s = min(delay_s * 2, cap_s)


class PartialStreamError(RuntimeError):
    """Never replay a request after emitting part of its response."""


class ModelOutputTruncated(PartialStreamError):
    """Completed stream explicitly reported an output limit, not a network failure."""


class UnsupportedResponseFormat(Exception):
    """Internal signal for explicit response_format rejection only."""


def research_completion(client, cfg, job, *, messages, on_delta=None):
    """Graph question: charge every request; never replay visible output."""
    control = ResearchRequest(cfg, job)
    return controlled_completion(client, cfg, control, messages=messages, on_delta=on_delta,
                                 completion=chat_completion, wire=build_wire_extra)


def controlled_completion(client, cfg, control, *, messages, on_delta, completion, wire, response_format=None):
    """One logical completion; JSON repair calls reuse the same control."""
    from .structured_output import unsupported_format

    leading = []

    def delta(text):
        control.check('接收流式响应')
        if control.buffered:
            return
        if not control.emitted:
            if not text.strip():
                leading.append(text)
                return
            text = ''.join(leading) + text
            control.emitted = True
        on_delta(text)

    def send():
        leading.clear()
        return completion(client, messages=messages, tools=[], model=cfg.model, temperature=None,
                          wire_extra=wire(cfg), response_format=response_format, retry_max=0,
                          on_delta=delta if control.stream else None, control=control)

    if on_delta is not None:
        control.stream = True
    while True:
        try:
            response = control.attempt(send)
            control.check('检查模型响应')
            choices = getattr(response, 'choices', None)
            if not choices:
                raise _EmptyResponse()
            choice = choices[0]
            finish = getattr(choice, 'finish_reason', None)
            message = getattr(choice, 'message', None)
            if getattr(message, 'refusal', None) or finish in ('content_filter', 'refusal'):
                raise control.error('模型拒答或内容被过滤，请调整问题')
            if finish == 'length':
                raise ModelOutputTruncated()
            if finish not in ('stop', None):
                raise control.error('模型未正常完成，未提交成果')
            content = getattr(message, 'content', None)
            if not isinstance(content, str) or not content.strip():
                raise _EmptyResponse()
            return response
        except StructuredOutputError:
            raise
        except ModelOutputTruncated:
            if control.buffered:
                raise
            raise control.error('模型输出达到长度上限，回答未完成') from None
        except Exception as exc:
            control.check()
            status = getattr(exc, 'status_code', None)
            if response_format and unsupported_format(exc) and control.can_retry:
                raise UnsupportedResponseFormat() from None
            kind = _classify_error(exc)
            if isinstance(exc, _EmptyResponse):
                kind = 'EMPTY_RESPONSE'
            elif isinstance(exc, PartialStreamError):
                kind = 'PARTIAL'
            elif isinstance(exc, TimeoutError):
                kind = 'TIMEOUT'
            elif isinstance(exc, (ModelConnectionError, ConnectionError)):
                kind = 'TRANSPORT'
            elif status == 429:
                kind = 'RATE_LIMIT'
            elif (status is None or kind == 'SERVER') and 'upstream response stream ended before completion' in str(exc).lower():
                kind = 'PARTIAL'
            http = f'HTTP {status} ' if type(status) is int and 100 <= status <= 599 else ''
            if kind not in ('TRANSPORT', 'TIMEOUT', 'PARTIAL', 'RATE_LIMIT', 'SERVER', 'EMPTY_RESPONSE'):
                reason = {400: '请求参数无效，请检查模型和输出设置', 401: '认证失败，请检查 API 密钥',
                          403: '无访问权限', 404: '接口或模型不存在', 422: '模型不支持请求参数'}.get(status)
                raise control.error(http + (reason or '模型请求失败，请检查接口配置与响应格式')) from None
            if not control.can_retry:
                if control.emitted:
                    raise control.error('流式输出中断，已显示部分回答，未自动重放') from None
                if kind in ('TRANSPORT', 'TIMEOUT', 'PARTIAL'):
                    reason = connection_error_message(exc, cfg.base_url, cfg.api_key, include_retention=False)
                    if kind == 'PARTIAL':
                        reason = '流式响应中断，未收到完整回答'
                    raise control.error(http + reason, ModelConnectionError) from None
                reason = {'RATE_LIMIT': '模型服务限流，请稍后重试', 'SERVER': '模型服务暂不可用，请稍后重试',
                          'EMPTY_RESPONSE': '模型返回空响应，请检查模型与输出设置'}[kind]
                raise control.error(http + reason) from None
            if kind == 'TRANSPORT' and getattr(client, '_harness_direct_recovery', False):
                control.direct = True
            # Preserve the original plain retry before switching to buffered SSE.
            if control.buffered and (kind == 'PARTIAL' or (kind in ('TRANSPORT', 'TIMEOUT') and control.attempts >= 2)):
                control.stream = True
                if control.job is not None:
                    job = control.job
                    job['transport_recoveries'] = job.get('transport_recoveries', 0) + 1
                    job['progress'] = control.location + ' · 连接中断，改用缓冲流式恢复当前分块'
            control.backoff()


def _stream_completion(client, kwargs, on_delta, control=None):
    from openai.types.chat import ChatCompletion
    content, calls, finish = [], {}, None
    emitted, reasoning, refused = False, [], []
    def publish(completion):
        choices = getattr(completion, 'choices', None)
        if choices:
            message = choices[0].message
            if control and (getattr(message, 'refusal', None) or choices[0].finish_reason in ('content_filter', 'refusal')):
                raise control.error('模型拒答或内容被过滤，请调整问题')
            if message.content:
                on_delta(message.content)
        return completion

    stream = client.chat.completions.create(**kwargs, stream=True)
    response = getattr(stream, "response", None)
    if control and not control.response and hasattr(stream, 'close'):
        control.response = stream
    if response is not None and "application/json" in response.headers.get("content-type", ""):
        try:
            response.read()
            return publish(ChatCompletion.model_validate(response.json()))
        finally:
            stream.close()
    # Some compatible providers ignore stream=True and return ordinary JSON.
    if isinstance(stream, ChatCompletion) or (getattr(stream, 'choices', None) and hasattr(stream.choices[0], 'message')):
        return publish(stream)
    try:
        for chunk in stream:
            if control:
                control.check('接收流式响应')
            if not chunk.choices:
                continue
            choice = chunk.choices[0]
            delta = choice.delta
            if control and (getattr(delta, 'refusal', None) or choice.finish_reason in ('content_filter', 'refusal')):
                raise control.error('模型拒答或内容被过滤，请调整问题')
            if delta.content:
                content.append(delta.content)
                emitted = True
                on_delta(delta.content)
            if getattr(delta, "reasoning_content", None):
                reasoning.append(delta.reasoning_content)
            if getattr(delta, "refusal", None):
                refused.append(delta.refusal)
            for part in delta.tool_calls or []:
                call = calls.setdefault(part.index, {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                if part.id:
                    call["id"] = part.id
                if part.function:
                    call["function"]["name"] += part.function.name or ""
                    call["function"]["arguments"] += part.function.arguments or ""
            if choice.finish_reason:
                finish = choice.finish_reason
        if finish is None:
            raise PartialStreamError("流式连接提前结束，未收到完成标记")
        if finish == "length":
            raise ModelOutputTruncated("模型输出达到长度上限，回答未完成")
        message = {"role": "assistant", "content": "".join(content) or ("".join(refused) or None)}
        if calls:
            message["tool_calls"] = [calls[i] for i in sorted(calls)]
        if reasoning:
            message["reasoning_content"] = "".join(reasoning)
        return ChatCompletion.model_validate({"id": "stream", "object": "chat.completion", "created": 0,
            "model": kwargs["model"], "choices": [{"index": 0, "message": message, "finish_reason": finish}]})
    except Exception as exc:
        if isinstance(exc,(ModelOutputTruncated, StructuredOutputError)):raise
        if emitted or calls:
            raise PartialStreamError('流式响应中断' if control else str(exc)) from exc
        raise
    finally:
        close = getattr(stream, "close", None)
        if close:
            close()
