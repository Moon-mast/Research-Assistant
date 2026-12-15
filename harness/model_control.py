"""One clock and wire budget for a research chunk or a graph question."""
from concurrent.futures import Future
from contextlib import contextmanager, suppress
import math
import random
import threading
import time


class StructuredOutputError(ValueError):
    """Safe to show in task status."""


class ResearchRequest:
    def __init__(self, cfg, job, *, buffered=False):
        self.job = job
        self.buffered = buffered
        self.cancel = job['cancel'] if job is not None else threading.Event()
        self.location = (job or {}).get('progress') or ('当前分块' if buffered else '图谱追问')
        self.stage = '准备请求'
        self.attempts = 0
        self.limit = min(3, 1 + max(0, cfg.llm_retry_max))
        self.timeout = float(cfg.request_timeout)
        if not math.isfinite(self.timeout) or self.timeout <= 0:
            raise StructuredOutputError('模型请求时限必须是有限正数')
        self.deadline = time.monotonic() + self.timeout
        self.delay = max(1, cfg.llm_retry_backoff_initial_ms) / 1000
        self.cap = max(self.delay, cfg.llm_retry_backoff_max_ms / 1000)
        self.direct = False
        self.stream = False
        self.emitted = False
        self.response = None

    @property
    def can_retry(self):
        return not self.emitted and self.attempts < self.limit

    def error(self, reason, cls=StructuredOutputError):
        return cls(f'【{self.location} · {self.stage}】{reason}（已尝试 {self.attempts} 次请求，上限 {self.limit} 次）。已完成成果保留。')

    def check(self, stage=None):
        if stage:
            self.stage = stage
        if self.cancel.is_set():
            raise self.error('任务已取消')
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise self.error(f'模型请求超时，已达到 {self.timeout:g} 秒总时限')
        return remaining

    def backoff(self):
        pause = min(self.cap, self.delay * random.uniform(.9, 1.1))
        self.cancel.wait(min(self.check('重试退避'), pause))
        self.check()
        self.delay = min(self.cap, self.delay * 2)

    def _headers(self, response):
        # HTTPX calls this even when a stream sends nothing but SSE comments.
        self.response = response
        self.check('接收流式响应' if self.stream else '读取响应')

    def _sending(self, request):
        self.check('等待模型响应')

    @contextmanager
    def transport(self, client):
        # Paper/research callers own a dedicated SDK client, never the chat client.
        http = getattr(client, '_client', None)
        if http is None or not hasattr(http, 'event_hooks'):
            yield
            return
        redirects = http.follow_redirects
        http.follow_redirects = False
        http.event_hooks['request'].append(self._sending)
        http.event_hooks['response'].append(self._headers)
        try:
            yield
        finally:
            http.event_hooks['request'].remove(self._sending)
            http.event_hooks['response'].remove(self._headers)
            http.follow_redirects = redirects
            self.response = None

    def attempt(self, operation):
        """Wait independently of SDK reads (including blocked headers and heartbeats).

        Only this caller may reserve, retry or publish a result. A late SDK read
        cannot start a retry, and stream callbacks also check the same deadline.
        """
        from .structured_output import reserve_request
        self.check('请求计费')
        if not self.can_retry:
            raise self.error('已达到请求上限')
        # Structured callers pre-charge the initial attempt before entering scope.
        if self.job is not None and (not self.buffered or self.attempts):
            try:
                reserve_request(self.job)
            except StructuredOutputError as exc:
                raise self.error(str(exc)) from None
        self.attempts += 1
        self.response = None
        done = threading.Event()
        result = Future()

        def send():
            try:
                self.check('等待模型响应')
                result.set_result(operation())
            except Exception as exc:
                result.set_exception(exc)
            finally:
                done.set()

        threading.Thread(target=send, daemon=True, name='research-model-request').start()
        try:
            while not done.wait(min(.05, self.check())):
                pass
            self.check()
        except StructuredOutputError:
            response = self.response
            if response is not None:
                # A transport may block close() behind the pending read. Cleanup
                # must not extend the caller's deadline or delay cancellation.
                def close_response():
                    with suppress(Exception):
                        response.close()
                with suppress(RuntimeError):
                    threading.Thread(target=close_response, daemon=True, name='research-model-close').start()
            raise
        return result.result()
