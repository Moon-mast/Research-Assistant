"""Bounded, retried metadata requests with HTTPS certificate verification."""
import time
import re
from http.client import IncompleteRead
from urllib.error import HTTPError,URLError
from urllib.parse import urlsplit
from urllib.request import Request,build_opener,HTTPRedirectHandler

HOSTS={'arxiv.org','export.arxiv.org','huggingface.co'}


def download_pdf(ident,path,opener,cancel,progress=lambda text:None,attempts=3,limit=100*1024*1024):
    """Restart failed transfers; never return a truncated or cancelled PDF."""
    if not re.fullmatch(r'(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?',ident):
        raise ValueError('arXiv 论文标识无效')
    deadline=time.monotonic()+300
    for attempt in range(attempts):
        if cancel.is_set():path.unlink(missing_ok=True);return False
        host=('arxiv.org','export.arxiv.org')[attempt%2]
        progress(f'连接 {host} · 第 {attempt+1}/{attempts} 次尝试')
        try:
            remaining=deadline-time.monotonic()
            if remaining<=0:raise TimeoutError('已达到单篇下载总时限')
            request=Request('https://'+host+'/pdf/'+ident,headers={'User-Agent':'Research-Assistant/0.15','Accept':'application/pdf'})
            with opener.open(request,timeout=min(90,remaining)) as response:
                expected=int(response.headers.get('Content-Length','0'))
                if expected>limit:raise ValueError('下载超过 100 MB 上限')
                length=0
                with path.open('wb') as target:
                    read=getattr(response,'read1',response.read)
                    while True:
                        if cancel.is_set():break
                        if time.monotonic()>deadline:raise TimeoutError('已达到单篇下载总时限')
                        piece=read(65536)
                        if not piece:break
                        length+=len(piece)
                        if length>limit:raise ValueError('下载超过 100 MB 上限')
                        target.write(piece)
                        progress(f'已下载 {length/1048576:.2f} MB'+(f' / {expected/1048576:.2f} MB' if expected else ''))
                if cancel.is_set():path.unlink(missing_ok=True);return False
                if expected and length!=expected:raise IncompleteRead(b'',expected-length)
            with path.open('rb') as stream:
                if stream.read(5)!=b'%PDF-':raise ValueError('服务器未返回 PDF，可能是访问限制页面')
            return True
        except (HTTPError,URLError,TimeoutError,OSError,IncompleteRead) as exc:
            path.unlink(missing_ok=True)
            if isinstance(exc,HTTPError) and exc.code not in (408,429,500,502,503,504):raise
            if attempt==attempts-1 or time.monotonic()>=deadline:
                raise OSError('论文下载连接中断或读取超时，已尝试官方备用地址；请检查系统代理或稍后重试。'+str(exc)) from exc
            progress('连接中断，准备重试并切换官方地址…')
            if cancel.wait(min(3*(attempt+1),max(0,deadline-time.monotonic()))):return False
        except Exception:
            path.unlink(missing_ok=True);raise


class PublicRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        p=urlsplit(newurl)
        if p.scheme!='https' or p.hostname!=urlsplit(req.full_url).hostname or p.username or p.password:
            raise ValueError('拒绝公开接口跳转到其他站点')
        return super().redirect_request(req,fp,code,msg,headers,newurl)


def fetch_metadata(url,opener=None,limit=4000000,attempts=2,cancel=None):
    p=urlsplit(url)
    if p.scheme!='https' or p.hostname not in HOSTS or p.username or p.password:
        raise ValueError('公开接口地址无效')
    request=Request(url,headers={'User-Agent':'Research-Assistant/0.15 (local desktop research tool)','Accept':'application/json, application/atom+xml'})
    deadline=time.monotonic()+30
    for attempt in range(attempts):
        if cancel is not None and cancel.is_set():raise InterruptedError('已取消检索')
        remaining=deadline-time.monotonic()
        if remaining<=0:raise TimeoutError('元数据检索超过总时限')
        try:
            # urllib inherits the Windows system proxy; default certificate validation stays enabled.
            with (opener or build_opener(PublicRedirect())).open(request,timeout=min(12,remaining)) as response:
                raw=bytearray()
                read=getattr(response,'read1',response.read)
                while True:
                    if cancel is not None and cancel.is_set():raise InterruptedError('已取消检索')
                    if time.monotonic()>=deadline:raise TimeoutError('元数据检索超过总时限')
                    piece=read(min(65536,limit+1-len(raw)))
                    if not piece:break
                    raw.extend(piece)
                    if len(raw)>limit:raise ValueError('接口响应超过大小上限')
                if hasattr(response,'headers') and int(response.headers.get('Content-Length',len(raw)))!=len(raw):
                    raise IncompleteRead(b'')
                return bytes(raw)
        except HTTPError as exc:
            if exc.code not in (429,500,502,503,504) or attempt==attempts-1:raise
        except (URLError,TimeoutError,OSError,IncompleteRead):
            if attempt==attempts-1:raise
        if cancel is None:time.sleep(3)
        elif cancel.wait(3):raise InterruptedError('已取消检索')
