"""Bounded arXiv discovery/download and deterministic CSV figures."""
import base64
import csv
import json
from datetime import datetime,timezone,timedelta
from .research_network import fetch_metadata, download_pdf
from io import StringIO
import math
from pathlib import Path
import re
import time
import uuid
import xml.etree.ElementTree as ET
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from .research_recommendation import rank_candidates, paper_key

ARXIV_ID=re.compile(r'(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?$')


class ArxivRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        parsed=urlsplit(newurl)
        if parsed.scheme!='https' or parsed.hostname not in ('arxiv.org','export.arxiv.org') or parsed.username or parsed.password:
            raise ValueError('拒绝跳转到非 arXiv HTTPS 地址')
        return super().redirect_request(req,fp,code,msg,headers,newurl)


class ResearchDiscoveryMixin:
    def _arxiv_candidates(self, query, newest, cancel=None):
        params={'search_query':'all:"'+query.strip().replace('"',' ')+'"','start':0,'max_results':10,'sortBy':'submittedDate' if newest else 'relevance','sortOrder':'descending'}
        failures=[]
        for host in ('export.arxiv.org','arxiv.org'):
            try:
                with self._research_search_lock:
                    pause=max(0,3-(time.monotonic()-self._research_last_search))
                    if pause and cancel is None:time.sleep(pause)
                    elif pause and cancel.wait(pause):raise InterruptedError('检索已取消')
                    try:raw=fetch_metadata('https://'+host+'/api/query?'+urlencode(params),build_opener(ArxivRedirect()),cancel=cancel)
                    finally:self._research_last_search=time.monotonic()
                break
            except InterruptedError:raise
            except Exception as exc:failures.append(str(exc))
        else:raise OSError('两个 arXiv 地址均未连接成功；请检查网络或代理后重试。'+failures[-1])
        root=ET.fromstring(raw);ns={'a':'http://www.w3.org/2005/Atom'};items=[]
        feedback=self.store.read('research_feedback',{})
        for entry in root.findall('a:entry',ns):
            uri=entry.findtext('a:id','',ns);ident=uri.split('/abs/')[-1]
            if not ARXIV_ID.fullmatch(ident):continue
            item={'id':ident,'title':' '.join(entry.findtext('a:title','',ns).split()),'abstract':' '.join(entry.findtext('a:summary','',ns).split()),
                  'authors':[a.findtext('a:name','',ns) for a in entry.findall('a:author',ns)],'published':entry.findtext('a:published','',ns)[:10],
                  'url':'https://arxiv.org/abs/'+ident,'pdf_url':'https://arxiv.org/pdf/'+ident,'feedback':feedback.get(ident,0),
                  'comment':entry.findtext('{http://arxiv.org/schemas/atom}comment',''),
                  'links':[link.get('href','') for link in entry.findall('a:link',ns)]}
            items.append(item)
        return items

    def research_search(self, query, newest=False, code_first=True):
        try:
            if not isinstance(query,str) or not query.strip() or len(query)>300:raise ValueError('请输入不超过 300 字的主题或论文名')
            items=self._arxiv_candidates(query,newest)
            with self.store.lock:
                self.store.write('research_candidates',{'query':query,'items':items,'newest':bool(newest),'fetched_at':time.time()})
            result=self.research_recommend(code_first)
            if newest:result['items'].sort(key=lambda i:i['published'],reverse=True)
            return result
        except Exception as exc:
            cached=self.store.read('research_candidates',{})
            if cached.get('query')==query and cached.get('items'):
                result=self.research_recommend(code_first)
                result['note']='本次查询失败，显示上次相同查询的缓存（非最新）：'+str(exc)+'；'+result.get('note','')
                result['cached']=True
                return result
            return {'ok':False,'msg':'arXiv 搜索失败：'+str(exc)}

    def research_weekly(self, refresh=False):
        """Current ISO week, community upvotes; never label old cache as current."""
        with self._research_weekly_lock:
            now=datetime.now(timezone(timedelta(hours=8)));year,week,_=now.isocalendar();key=f'{year}-W{week:02d}'
            cache=self.store.read('research_weekly',{})
            if not refresh and cache.get('verified_week') and cache.get('week')==key and time.time()-cache.get('fetched_at',0)<21600:
                with self._lock:self._research_search_cache.update({i['id']:i for i in cache.get('items',[])})
                return {'ok':True,**cache,'cached':True,'stale':False}
            try:
                rows=json.loads(fetch_metadata('https://huggingface.co/api/daily_papers?'+urlencode({'week':key,'limit':100})))
                if not isinstance(rows,list):raise ValueError('热门榜响应格式错误')
                items=[];seen=set()
                for row in rows:
                    paper=row.get('paper',{});ident=str(paper.get('id',''))
                    if not ARXIV_ID.fullmatch(ident) or ident in seen:continue
                    # The upstream trending sort can ignore week; verify collection dates locally.
                    submitted=str(paper.get('submittedOnDailyAt') or row.get('publishedAt',''))[:10]
                    try:collected=datetime.fromisoformat(submitted).isocalendar()
                    except ValueError:continue
                    if (collected.year,collected.week)!=(year,week):continue
                    seen.add(ident)
                    items.append({'id':ident,'title':str(paper.get('title') or row.get('title','')),
                        'abstract':str(paper.get('summary') or row.get('summary','')),'authors':[a.get('name','') for a in paper.get('authors',[])],
                        'published':str(paper.get('publishedAt',''))[:10],'collected':submitted,'upvotes':int(paper.get('upvotes',0) or 0),
                        'url':'https://arxiv.org/abs/'+ident,'pdf_url':'https://arxiv.org/pdf/'+ident,
                        'community_url':'https://huggingface.co/papers/'+ident,'links':[str(paper.get('githubRepo',''))]})
                items.sort(key=lambda i:i['upvotes'],reverse=True);items=items[:10]
                cache={'week':key,'verified_week':True,'fetched_at':time.time(),'items':items,'source':'Hugging Face Daily Papers：本周收录论文按当前社区赞数排序，主要覆盖 AI/计算机领域，非全学科引用榜。'}
                self.store.write('research_weekly',cache)
                with self._lock:self._research_search_cache.update({i['id']:i for i in items})
                return {'ok':True,**cache,'cached':False,'stale':False}
            except Exception as exc:
                if cache.get('items'):
                    with self._lock:self._research_search_cache.update({i['id']:i for i in cache['items']})
                    return {'ok':True,**cache,'cached':True,'stale':True,'warning':'更新失败，显示旧缓存：'+str(exc)}
                return {'ok':False,'msg':'每周热门获取失败：'+str(exc)}

    def _interest_library(self):
        library=[]
        for item in self.papers_list()['items']:
            try:
                p=self._paper_record(item['id']);blocks=[];size=0
                for block in p.get('blocks',[]):
                    if size>=18000:break
                    text=block['text'][:18000-size];blocks.append({'text':text,'page':block['page']});size+=len(text)
                library.append({'id':p['id'],'title':p['title'],'arxiv_id':p.get('arxiv_id'),
                                'text':(p['title']+' ')*3+' '.join(b['text'] for b in blocks),'blocks':blocks})
            except (ValueError,OSError):continue
        return library

    def research_recommend(self, code_first=True):
        try:
            candidates=self.store.read('research_candidates',{'items':[],'query':''})
            library=self._interest_library()
            items=rank_candidates(candidates['items'],library,candidates.get('query',''),
                                  self.store.read('research_feedback',{}),self.store.read('research_engagement',{}),bool(code_first))
            with self._lock:self._research_search_cache={i['id']:i for i in self.store.read('research_weekly',{}).get('items',[])+items}
            return {'ok':True,'items':items,'note':f'基于本机 {len(library)} 篇论文的标题及最多前 18000 字正文，与新论文摘要进行内容匹配；点击为弱信号，赞踩影响相似主题。推荐不等于全文评审；GitHub 链接未经运行验证。当前为单用户本地推荐，未使用协同过滤。'}
        except Exception as exc:return {'ok':False,'msg':'论文推荐失败：'+str(exc)}

    def research_feedback(self, ident, value):
        if not ARXIV_ID.fullmatch(str(ident)) or type(value) is not int or value not in (-1,0,1):return {'ok':False,'msg':'反馈参数无效'}
        return self._research_signal(ident,value)

    def research_click(self, ident):
        if not ARXIV_ID.fullmatch(str(ident)):return {'ok':False,'msg':'论文标识无效'}
        return self._research_signal(ident,None)

    def _research_signal(self, ident, vote):
        source=self._research_search_cache.get(ident)
        if not source:
            source=next((i for i in self.store.read('research_candidates',{}).get('items',[]) if i['id']==ident),None)
        if not source:return {'ok':False,'msg':'请先查询论文后再提交反馈'}
        with self.store.lock:
            key=paper_key(ident);rows=self.store.read('research_engagement',{});state=rows.get(key,{})
            state.update(title=source['title'],abstract=source['abstract'],updated=time.time())
            if vote is None:state['clicks']=min(100,state.get('clicks',0)+1)
            else:
                feedback=self.store.read('research_feedback',{});feedback.pop(ident,None);feedback.pop(key,None);feedback[key]=vote
                feedback=dict(list(feedback.items())[-1000:])
                self.store.write('research_feedback',feedback)
            rows[key]=state
            rows=dict(sorted(rows.items(),key=lambda pair:pair[1]['updated'],reverse=True)[:500])
            self.store.write('research_engagement',rows)
        return {'ok':True,'feedback':vote,'clicks':state.get('clicks',0)}

    def research_download(self, ids):
        with self._lock:
            candidates=dict(self._research_search_cache)
        if not isinstance(ids,list) or not 1<=len(ids)<=10 or any(i not in candidates for i in ids):return {'ok':False,'msg':'请先搜索并选择 1–10 篇结果'}
        def run(job):
            imported=[];errors=[]
            for index,ident in enumerate(ids,1):
                if job['cancel'].is_set():return {'imported':imported,'errors':errors}
                with self._lock:job['progress']=f'下载 arXiv PDF {index}/{len(ids)}'
                path=self.store.root/'research-downloads'/(uuid.uuid4().hex+'.pdf');path.parent.mkdir(parents=True,exist_ok=True)
                try:
                    with self._research_search_lock:
                        pause=max(0,3-(time.monotonic()-self._research_last_search))
                        if pause and job['cancel'].wait(pause):return {'imported':imported,'errors':errors}
                        try:
                            complete=download_pdf(ident,path,build_opener(ArxivRedirect()),job['cancel'],
                                progress=lambda text:job.update(progress=f'下载 PDF {index}/{len(ids)} · '+text))
                            if not complete:return {'imported':imported,'errors':errors}
                        finally:self._research_last_search=time.monotonic()
                    result=self.paper_import(str(path),research=True,cancel=job['cancel'],progress=lambda page,total,ocr:job.update(progress=f'导入下载论文 · 第 {page}/{total} 页'+(' · 本机 OCR' if ocr else '')))
                    if not result['ok']:raise ValueError(result['msg'])
                    record=self._paper_record(result['id']);source=candidates[ident]
                    match=re.search(r'v(\d+)$',ident)
                    record.update(title=source['title'],arxiv_id=re.sub(r'v\d+$','',ident),version=int(match[1]) if match else 0,
                                  metadata={'title':source['title'],'authors':', '.join(source['authors'])},source_url=source['url'],published=source['published'])
                    self._paper_save(record);imported.append({'id':record['id'],'title':record['title'],'existing':result.get('existing',False)})
                except Exception as exc:errors.append({'id':ident,'error':str(exc)})
                finally:path.unlink(missing_ok=True)
            return {'imported':imported,'errors':errors}
        return self._research_start('download',run)

    def research_csv_choose(self, chart_type='auto'):
        try:
            import webview
            paths=webview.windows[0].create_file_dialog(webview.OPEN_DIALOG,allow_multiple=False,file_types=('CSV (*.csv)',))
            return self.research_csv(str(paths[0]),chart_type) if paths else {'ok':True,'cancelled':True}
        except Exception as exc:return {'ok':False,'msg':str(exc)}

    def research_csv(self, path, chart_type='auto'):
        try:
            from .research_charts import build_chart
            report,image=build_chart(path,chart_type)
            report['id']=uuid.uuid4().hex
            folder=self.store.root/'research-images'
            target=folder/(report['id']+'.png')
            with image:
                folder.mkdir(parents=True,exist_ok=True)
                try:
                    image.save(target)
                    self._research_save(report)
                except Exception:
                    target.unlink(missing_ok=True)
                    raise
            return {'ok':True,'report_id':report['id'],'chart_type':report['chart_type']}
        except Exception as exc:return {'ok':False,'msg':'CSV 分析失败：'+str(exc)}

    def research_image(self, ident):
        try:
            self._research_report(ident);path=self.store.root/'research-images'/(ident+'.png')
            return {'ok':True,'url':'data:image/png;base64,'+base64.b64encode(path.read_bytes()).decode()} if path.is_file() else {'ok':True,'url':''}
        except (ValueError,OSError) as exc:return {'ok':False,'msg':str(exc)}
