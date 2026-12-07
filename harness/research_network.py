"""Bounded, retried metadata requests with HTTPS certificate verification."""
import time
from urllib.error import HTTPError,URLError
from urllib.parse import urlsplit
from urllib.request import Request,build_opener,HTTPRedirectHandler

HOSTS={'arxiv.org','export.arxiv.org','huggingface.co'}


class PublicRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        p=urlsplit(newurl)
        if p.scheme!='https' or p.hostname!=urlsplit(req.full_url).hostname or p.username or p.password:
            raise ValueError('拒绝公开接口跳转到其他站点')
        return super().redirect_request(req,fp,code,msg,headers,newurl)


def fetch_metadata(url,opener=None,limit=4000000,attempts=2):
    p=urlsplit(url)
    if p.scheme!='https' or p.hostname not in HOSTS or p.username or p.password:
        raise ValueError('公开接口地址无效')
    request=Request(url,headers={'User-Agent':'Research-Assistant/0.15 (local desktop research tool)','Accept':'application/json, application/atom+xml'})
    for attempt in range(attempts):
        try:
            # urllib inherits the Windows system proxy; default certificate validation stays enabled.
            with (opener or build_opener(PublicRedirect())).open(request,timeout=12) as response:
                raw=response.read(limit+1)
                if len(raw)>limit:raise ValueError('接口响应超过大小上限')
                return raw
        except HTTPError as exc:
            if exc.code not in (429,500,502,503,504) or attempt==attempts-1:raise
        except (URLError,TimeoutError,OSError):
            if attempt==attempts-1:raise
        time.sleep(3)
