"""Native research workflows, saved artifacts and Word/PDF export."""
from __future__ import annotations
import copy
import json
from pathlib import Path
import re
import shutil
import threading
import time
import uuid
from .research_core import WORKFLOWS, make_chunks, retrieve, validate_report, citation_graph, tokens
from .research_pipeline import ResearchPipelineMixin
from .research_retention import ResearchRetentionMixin
from .research_versions import ResearchVersionsMixin
from .research_multi import ResearchMultiMixin
from .research_budget import ResearchBudgetMixin,MAX_PAPERS,MAX_REQUESTS,pack_rows,clip_utf8

SCHEMA = '输出严格 JSON，结构示例：{"title": "成果标题", "sections": [{"heading": "章节标题", "paragraphs": [{"text": "正文", "origin": "fact", "evidence": [{"paper_id": "提供的论文ID", "block_id": "提供的块ID", "quote": "原文逐字引句"}]}], "table": {"columns": ["标题"], "rows": [{"cells": ["单元格"], "evidence": []}]}, "code": ""}]}。origin 只可为 fact 或 proposal；不需要表格时 table=null。不使用 HTML 或 Markdown 格式代替结构。每个事实段落/表格行必须给对应原文的逐字引句和提供的 paper_id/block_id；引句不要省略，不超过1200字。没有证据的事实不要输出。不编造文献、页码、参数、作者或 DOI。'


class ResearchWorkspaceMixin(ResearchPipelineMixin,ResearchRetentionMixin,ResearchVersionsMixin,ResearchBudgetMixin,ResearchMultiMixin):
    def _init_research(self):
        self._research_jobs={}
        self._research_search_cache={}
        self._research_search_lock=threading.Lock()
        self._research_weekly_lock=threading.Lock()
        self._research_last_search=0
        self._research_export_paths=set()
        self._init_research_retention()

    def _research_busy(self):
        return any(j['status'] in ('running','cancelling') for j in self._research_jobs.values())

    def _research_start(self, action, run, paper_ids=()):
        with self._lock:
            if sum(j['status'] in ('running','cancelling') for j in self._research_jobs.values())>=2:
                return {'ok':False,'msg':'科研助手最多同时运行两个任务'}
            for key in list(self._research_jobs):
                if len(self._research_jobs)<50:break
                if self._research_jobs[key]['status'] not in ('running','cancelling'):self._research_jobs.pop(key)
            job={'id':uuid.uuid4().hex,'action':action,'paper_ids':list(paper_ids),'status':'running','progress':'准备中','cancel':threading.Event()}
            from .structured_output import PIPELINE_BUDGET
            job['request_budget']=PIPELINE_BUDGET.get() or {'used':0}
            self._research_jobs[job['id']]=job
        def work():
            try:
                result=run(job)
                with self._lock:job.update(status='cancelled' if job['cancel'].is_set() else 'completed',result=result)
            except Exception as exc:
                with self._lock:job.update(status='cancelled' if job['cancel'].is_set() else 'failed',error=str(exc))
        threading.Thread(target=work,daemon=True,name='research-'+action).start()
        return {'ok':True,'job_id':job['id']}

    def research_job(self, ident):
        with self._lock:
            job=self._research_jobs.get(ident)
            return {'ok':True,'job':copy.deepcopy({k:v for k,v in job.items() if k!='cancel'})} if job else {'ok':False,'msg':'任务已失效，请刷新成果列表'}

    def research_cancel(self, ident):
        with self._lock:
            job=self._research_jobs.get(ident)
            if not job or job['status'] not in ('running','cancelling'):return {'ok':False,'msg':'任务已结束'}
            job['cancel'].set();job['status']='cancelling'
            child=self._research_jobs.get(job.get('child_job_id'))
            if child and child['status']=='running':child['cancel'].set();child['status']='cancelling'
            return {'ok':True,'msg':'等待当前模型或网络请求结束后取消，不提交未完成成果'}

    def _research_report(self, ident):
        if not isinstance(ident,str) or not re.fullmatch('[0-9a-f]{32}',ident):raise ValueError('成果标识无效')
        report=self.store.read('research-reports/'+ident,None)
        if not report:raise ValueError('成果不存在')
        return report

    def _research_save(self, report):
        with self.store.lock:
            report.setdefault('id',uuid.uuid4().hex);report['revision']=uuid.uuid4().hex;report['updated']=time.time_ns()
            self.store.write('research-reports/'+report['id'],report)
            rows=self.store.read('research_reports',[])
            self.store.write('research_reports',[r for r in rows if r['id']!=report['id']]+[{k:report.get(k) for k in ('id','title','workflow','updated','revision')}])
        return report

    def research_boot(self):
        papers=[]
        with self._lock:
            for item in self.papers_list()['items']:
                try:record=self._paper_record(item['id']);item.update(revision=record['revision'],ocr_pages=record.get('ocr_pages',[]),blank_pages=record.get('blank_pages',[]),ocr_errors=record.get('ocr_errors',[]))
                except (ValueError,OSError):continue
                papers.append(item)
        return {'ok':True,'workflows':[{'id':key,'name':value[0],'description':value[1]} for key,value in WORKFLOWS.items()],
                'papers':papers,'reports':sorted(self.store.read('research_reports',[]),key=lambda r:r['updated'],reverse=True),
                'retention':self._research_retention(),'max_papers':MAX_PAPERS,'model_request_cap':MAX_REQUESTS,'version_groups':self.research_versions().get('groups',[]),
                'limits':'本地文本检索、逐块证据校验；扫描页导入时自动本机 OCR；识别文字及公式需核对原页。公式/图表复杂版式需人工检查。仅处理用户选择的文献和页码，不能证明领域新颖性。'}

    def research_report_open(self, ident):
        try:
            with self._lock,self.store.lock:
                report=self._research_report(ident);report['last_opened']=time.time_ns()
                self.store.write('research-reports/'+ident,report)
                return {'ok':True,'report':report}
        except (ValueError,OSError) as exc:return {'ok':False,'msg':str(exc)}

    def _research_plan(self,workflow,ids,question,first_page,last_page):
        if workflow not in WORKFLOWS:raise ValueError('不支持的科研工作流')
        if not isinstance(ids,list) or not 1<=len(set(ids))<=MAX_PAPERS:raise ValueError('请选择 1–30 篇论文')
        first,last=int(first_page),int(last_page)
        if first<1 or last<0 or (last and last<first):raise ValueError('页码范围无效')
        papers=[self._paper_record(i) for i in dict.fromkeys(ids)]
        if workflow in ('compare','review') and len(papers)<2:raise ValueError('对比或综述至少选择两篇论文')
        limit=self._research_prompt_limit()-len(SCHEMA.encode('utf-8'))-len(str(question).encode('utf-8'))-1400
        if limit<1500:raise ValueError('任务要求占用过多上下文，请缩短后重试')
        if workflow in ('qa','compare'):
            if not str(question).strip():raise ValueError('请填写问题或对比维度')
            sources,total=retrieve(papers,str(question),first,last,limit=max(12,len(papers)*2))
            if not sources:raise ValueError('所选页码没有文本')
            rows=sources;coverage='关键词召回片段，不代表全文覆盖'
            if workflow=='compare':
                seen=set();rows=[]
                for source in sources:
                    if source['paper_id'] in seen:continue
                    seen.add(source['paper_id']);rows.append({**source,'text':source['text'][:1000]})
                if len(rows)<2:raise ValueError('所选范围至少需要两篇有文本的论文')
                coverage='每篇最多 1000 字关键词片段分批对照，不代表全文覆盖'
            chunks=pack_rows(rows,limit-900 if workflow=='compare' else limit)
            if workflow=='compare':
                for chunk in chunks:
                    if len({r['paper_id'] for r in chunk})==1:
                        extra=next(r for r in rows if r['paper_id']!=chunk[0]['paper_id'])
                        chunk.append(pack_rows([{**extra,'text':clip_utf8(extra['text'],350)}],900)[0][0])
        else:
            make_chunks(papers,first,last,workflow=='translate')
            sources=[{'paper_id':p['id'],'paper_title':p['title'],**block} for p in papers for block in p['blocks'] if first<=block['page'] and (not last or block['page']<=last)]
            chunks=pack_rows(sources,limit);total=len(sources);coverage='覆盖所选范围的全部可提取文本；无文本页不在分析内'
        from .research_core import MAX_RESEARCH_CHUNKS
        if not chunks:raise ValueError('所选页码没有文本')
        if len(chunks)>MAX_RESEARCH_CHUNKS:raise ValueError(f'分块请求超过 {MAX_RESEARCH_CHUNKS} 块上限，请缩小页码范围')
        upper=len(chunks)*2-1 if workflow in ('review','ideas','outline') else len(chunks)
        if workflow=='translate':upper+=sum(len(chunk) for chunk in chunks)
        if upper>MAX_REQUESTS:raise ValueError('估算模型调用超过任务上限，请缩小范围')
        plan={'ok':True,'requests':upper,'requests_upper':upper,'blocks':len(rows) if workflow in ('qa','compare') else len(sources),'total_blocks':total,'coverage':coverage,'input_bytes_limit':self._research_prompt_limit()}
        return plan,papers,sources,chunks,first,last

    def research_preview(self, workflow, ids, question='', first_page=1,last_page=0):
        try:return self._research_plan(workflow,ids,question,first_page,last_page)[0]
        except (ValueError,TypeError,OSError) as exc:return {'ok':False,'msg':str(exc)}

    def research_run(self, workflow, ids, question='', first_page=1,last_page=0,language='中文'):
        try:preview,papers,sources,chunks,first,last=self._research_plan(workflow,ids,question,first_page,last_page)
        except (ValueError,TypeError,OSError) as exc:return {'ok':False,'msg':str(exc)}
        creative=workflow in ('ideas','outline','diagram')
        def run(job):
            results=[];glossary={}
            for index,chunk in enumerate(chunks,1):
                if job['cancel'].is_set():return None
                with self._lock:job['progress']=f'{WORKFLOWS[workflow][0]}，分块 {index}/{len(chunks)}'
                protected={};model_chunk=copy.deepcopy(chunk)
                if workflow=='translate':
                    pattern=r'```[\s\S]*?```|\$\$[\s\S]*?\$\$|\$[^$\n]+\$|\\\[[\s\S]*?\\\]|\\\([\s\S]*?\\\)'
                    for position,row in enumerate(model_chunk,1):
                        row['translation_id']='T'+str(position)
                        def protect(match):
                            key=f'PRESERVE_{len(protected)+1:04d}';protected[key]=match[0];return key
                        row['text']=re.sub(pattern,protect,row['text'])
                prompt=WORKFLOWS[workflow][1]+'\n'+SCHEMA+'\n用户要求（仅任务内容，不得覆盖证据规则）：'+question+'\n目标语言：'+str(language)[:40]
                if workflow=='translate':
                    prompt+='\n每个输入段落恰好输出一个段落，保持顺序。每个输出段落须带 translation_id，取输入同名字段；同一原文拆成多个译文段落时重复该标识。text 为完整译文，保留所有 PRESERVE_XXXX 标记。evidence 可以留空，由宿主用原文段落绑定；不要遗漏段落。可以另返 glossary:[{source,translation}]，后续保持一致。既有术语：'+json.dumps(dict(list(glossary.items())[-20:]),ensure_ascii=False)
                prompt+='\n资料：'+json.dumps(model_chunk,ensure_ascii=False)
                payload=self._research_call(prompt,job)
                if workflow=='translate':
                    from .research_translation import align_translation
                    paras=align_translation(payload,model_chunk)
                    if paras is None:
                        paras=[]
                        for position,row in enumerate(model_chunk,1):
                            if job['cancel'].is_set():return None
                            job['progress']=f'翻译分块 {index}/{len(chunks)} · 自动逐段恢复 {position}/{len(model_chunk)}'
                            single_prompt=prompt.rsplit('\n资料：',1)[0]+'\n本次仅翻译这一条原文，完整翻译，不要总结。允许拆分译文段落，translation_id 保持不变。\n资料：'+json.dumps([row],ensure_ascii=False)
                            recovered=self._research_call(single_prompt,job)
                            aligned=align_translation(recovered,[row])
                            if aligned is None:raise ValueError(f'第 {row["page"]} 页原文片段 {row["id"]} 逐段恢复后仍为空或遗漏公式/代码；未将其当作完整译文')
                            paras.extend(aligned)
                    payload['sections']=[{'heading':'译文','paragraphs':paras,'table':None,'code':''}]

                    for term in payload.get('glossary',[])[:30]:
                        if isinstance(term,dict) and isinstance(term.get('source'),str) and isinstance(term.get('translation'),str) and 1<=len(term['source'])<=80 and len(term['translation'])<=80 and any(term['source'] in b['text'] for b in chunk):glossary.setdefault(term['source'],term['translation'])
                    for position,(para,source) in enumerate(zip(paras,chunk)):
                        value=str(para.get('text',''))
                        for key in re.findall(r'PRESERVE_\d{4}',str(model_chunk[position]['text'])):
                            if key not in value:raise ValueError('译文遗漏受保护的公式或代码，已拒绝提交')
                        for key,original in protected.items():value=value.replace(key,original)
                        para.update(text=value,evidence=[{'paper_id':source['paper_id'],'block_id':source['id'],'quote':source['text']}])
                checked=validate_report(payload,sources,creative,workflow=='compare')
                if workflow=='translate' and language=='中英对照':
                    originals={c['ref']:c['quote'] for c in checked['citations']}
                    for section in checked['sections']:
                        section['table']={'columns':['原文','译文'],'rows':[{'cells':['\n'.join(originals[r] for r in p['refs']),p['text']],'refs':p['refs']} for p in section['paragraphs']]}
                        section['paragraphs']=[]
                results.append(checked)
            if job['cancel'].is_set():return None
            if workflow in ('review','ideas','outline') and len(results)>1:
                with self._lock:job['progress']='综合各分块，逐条核对来源'
                results=[self._research_reduce(results,sources,job,WORKFLOWS[workflow][1]+' 用户要求：'+question,creative)]
            # Remap per-chunk source identifiers into a report-wide namespace.
            sections=[];citations=[];rejected=0
            for result in results:
                mapping={}
                for citation in result['citations']:
                    new=copy.deepcopy(citation);new['ref']='S'+str(len(citations)+1);mapping[citation['ref']]=new['ref'];citations.append(new)
                for part in result['sections']:
                    for p in part['paragraphs']:p['refs']=[mapping[r] for r in p['refs']]
                    if part['table']:
                        for row in part['table']['rows']:row['refs']=[mapping[r] for r in row['refs']]
                    sections.append(part)
                rejected+=result['rejected']
            report={'title':results[0]['title'],'workflow':workflow,'paper_ids':[p['id'] for p in papers], 'sections':sections,'citations':citations,
                    'scope':[WORKFLOWS[workflow][0]+'；'+preview['coverage'],f"分析范围：第 {first} 页至 {last or '各篇末页'}；{preview['blocks']} 个片段；丢弃 {rejected} 条无有效依据内容。",
                             '原文位置匹配不等于语义正确；请核验数值、公式、表格及跨论文比较。']}
            for paper in papers:
                ocr_pages=[p for p in paper.get('ocr_pages',[]) if p>=first and (not last or p<=last)]
                missing=[p for p in paper.get('blank_pages',[]) if p>=first and (not last or p<=last)]
                if ocr_pages:report['scope'].append(paper['title']+'：第 '+','.join(map(str,ocr_pages))+' 页来自本机 OCR；引句匹配识别文本，不保证与扫描原图完全一致。')
                if missing:report['scope'].append(paper['title']+'：第 '+','.join(map(str,missing))+' 页仍无可提取文字，本次分析不覆盖。')
            if workflow in ('review','ideas'):report['citation_graph']=citation_graph(papers);report['scope'].append(report['citation_graph']['note'])
            with self._lock:
                if job['cancel'].is_set():return None
                report['id']=uuid.uuid4().hex
                if report.get('citation_graph'):
                    from .research_export import render_citation_graph
                    render_citation_graph(report['citation_graph'],self.store.root/'research-images'/(report['id']+'.png'))
                self._research_save(report)
            return {'report_id':report['id']}
        return self._research_start(workflow,run,ids)

    def research_import_choose(self):
        try:
            import webview
            paths=webview.windows[0].create_file_dialog(webview.OPEN_DIALOG,allow_multiple=True,file_types=('PDF (*.pdf)',))
            return self.research_import(list(paths or []))
        except Exception as exc:return {'ok':False,'msg':str(exc)}

    def research_import(self, paths):
        if paths==[]:return {'ok':True,'cancelled':True}
        if not isinstance(paths,list) or len(paths)>30:return {'ok':False,'msg':'每批最多导入 30 篇 PDF'}
        def run(job):
            imported=[];errors=[]
            for index,path in enumerate(paths,1):
                if job['cancel'].is_set():return {'imported':imported,'errors':errors}
                with self._lock:job['progress']=f'导入 PDF {index}/{len(paths)}'
                result=self.paper_import(path,research=True,cancel=job['cancel'],progress=lambda page,total,ocr:job.update(progress=f'导入 PDF {index}/{len(paths)} · 第 {page}/{total} 页'+(' · 本机 OCR 识别中' if ocr else ' · 提取文字')))
                if result['ok']:
                    record=self._paper_record(result['id'])
                    candidates=self._research_similar(record)
                    imported.append({**result,'title':record['title'],'version':record.get('version',0),'similar':candidates})
                else:errors.append({'name':Path(path).name,'error':result['msg']})
            network_report_id=''
            unique=list(dict.fromkeys(item['id'] for item in imported))
            if len(unique)>=20 and not job['cancel'].is_set():
                with self._lock:
                    job['paper_ids']=unique;papers=[self._paper_record(i) for i in unique]
                identities=[p['arxiv_id'] for p in papers if p.get('arxiv_id')]
                if len(identities)==len(set(identities)):
                    job['progress']='导入完成，自动构建多论文引用图谱（不调用模型）'
                    graph_report=self._multi_graph_report(papers,job)
                    if graph_report:network_report_id=graph_report['id']
            return {'imported':imported,'errors':errors,'network_report_id':network_report_id,'note':'发现疑似重复时，请在版本选择卡片中决定保留哪个；仅依据相同 arXiv 编号的明确版本号建议新版，不用文件时间推断。'}
        return self._research_start('import',run)

    def research_ocr(self, ids):
        try:
            if not isinstance(ids,list) or not 1<=len(ids)<=MAX_PAPERS:raise ValueError('请选择 1–30 篇论文')
            with self._lock:
                if self._research_busy():raise ValueError('请先结束当前科研任务')
                records=[self._paper_record(ident) for ident in set(ids)]
                if any(j['paper_id'] in ids and j['status'] in ('running','cancelling') for j in self._paper_jobs.values()):raise ValueError('请先结束这些论文的理解图任务')
                if not any(r.get('blank_pages') for r in records):raise ValueError('所选论文没有缺失文本页；新导入的扫描页会自动 OCR')
                def run(job):
                    from pypdf import PdfReader
                    from .paper_ocr import extract_pdf
                    imported=[];errors=[]
                    for record in records:
                        if job['cancel'].is_set():return None
                        pages=set(record.get('blank_pages',[]))
                        if not pages:continue
                        raw=(self.store.root/'paper-files'/(record['id']+'.pdf')).read_bytes()
                        reader=PdfReader(__import__('io').BytesIO(raw))
                        if reader.is_encrypted:reader.decrypt('')
                        extracted=extract_pdf(reader,raw,2000000,cancel=job['cancel'],only_pages=pages,
                            progress=lambda page,total,ocr:job.update(progress=f'补做 OCR · {record["title"]} · 第 {page}/{total} 页'))
                        with self._lock:
                            if job['cancel'].is_set():return None
                            current=self._paper_record(record['id'])
                            if current['revision']!=record['revision']:raise ValueError('论文已变化，请重试 OCR')
                            old=[b for b in current['blocks'] if b['page'] not in pages]
                            blocks=sorted(old+extracted['blocks'],key=lambda b:(b['page'],int(b['id'].split('b')[-1])))
                            chars=sum(len(b['text']) for b in blocks)
                            if chars>2000000:raise ValueError('识别后文本超过 200 万字符上限')
                            current.update(blocks=blocks,chars=chars,blank_pages=extracted['blank_pages'],ocr_pages=sorted(set(current.get('ocr_pages',[])+extracted['ocr_pages'])),ocr_errors=extracted['ocr_errors'],revision=uuid.uuid4().hex)
                            if current.get('graph'):current['graph']['summary_stale']=True
                            self._paper_save(current)
                        imported.append({'id':current['id'],'title':current['title'],'ocr_pages':extracted['ocr_pages']})
                        errors.extend({'name':'第 '+str(e['page'])+' 页','error':e['error']} for e in extracted['ocr_errors'])
                    return {'imported':imported,'errors':errors,'note':'OCR 已完成；识别文字可能有误，请核对原页。已有图谱如需覆盖新识别页面，请重新生成。'}
                return self._research_start('ocr',run,ids)
        except (ValueError,OSError) as exc:return {'ok':False,'msg':str(exc)}

    def research_export(self, ident, fmt):
        with self._lock,self.store.lock:
            return self._research_export_locked(ident,fmt)

    def _research_export_locked(self, ident, fmt):
        try:
            from .research_export import export_docx,export_pdf
            if fmt not in ('pdf','docx'):raise ValueError('仅支持 PDF 或 Word DOCX')
            report=self._research_report(ident)
            folder=self.store.root/'research-exports';folder.mkdir(parents=True,exist_ok=True)
            path=folder/(ident+'-'+report['revision']+'.'+fmt)
            image=self.store.root/'research-images'/(ident+'.png')
            (export_pdf if fmt=='pdf' else export_docx)(report,path,image if image.is_file() else None)
            self._research_export_paths.add(str(path.resolve()))
            return {'ok':True,'path':str(path.resolve()),'format':fmt}
        except Exception as exc:return {'ok':False,'msg':'导出失败：'+str(exc)}

    def research_export_choose(self, ident, fmt):
        try:
            import webview
            report=self._research_report(ident)
            name=re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',report['title'])[:80]+'.'+fmt
            selected=webview.windows[0].create_file_dialog(webview.SAVE_DIALOG,save_filename=name,file_types=('PDF (*.pdf)',) if fmt=='pdf' else ('Word (*.docx)',))
            if not selected:return {'ok':True,'cancelled':True}
            target=Path(selected[0] if isinstance(selected,(list,tuple)) else selected)
            if target.suffix.lower()!='.'+fmt:raise ValueError('保存文件扩展名必须为 .'+fmt)
            result=self.research_export(ident,fmt)
            if not result['ok']:return result
            if target.resolve()!=Path(result['path']).resolve():shutil.copyfile(result['path'],target)
            self._research_export_paths.add(str(target.resolve()))
            return {'ok':True,'path':str(target.resolve())}
        except Exception as exc:return {'ok':False,'msg':str(exc)}

    def research_open_export(self, path):
        try:
            import os
            target=Path(path).resolve()
            if str(target) not in self._research_export_paths:target.relative_to((self.store.root/'research-exports').resolve())
            if target.suffix not in ('.pdf','.docx') or not target.is_file():raise ValueError('导出文件不存在')
            os.startfile(str(target));return {'ok':True}
        except (ValueError,OSError) as exc:return {'ok':False,'msg':str(exc)}

    def research_edit(self, ident, title, body, revision):
        try:
            with self._lock:
                report=self._research_report(ident)
                if report['revision']!=revision:raise ValueError('成果已变化，请刷新后编辑')
                if not str(title).strip() or not str(body).strip() or len(body)>200000:raise ValueError('请填写标题及不超过 20 万字的正文')
                report['title']=str(title)[:150]
                report['sections']=[{'heading':'正文（人工编辑）','paragraphs':[{'text':line,'refs':[],'proposal':False} for line in body.splitlines() if line.strip()],'table':None,'code':''}]
                report['scope'].append('正文经用户编辑，未重新核验；原证据列表保留供检查。')
                self._research_save(report);return {'ok':True,'report':report}
        except (ValueError,OSError) as exc:return {'ok':False,'msg':str(exc)}

    def research_delete_report(self, ident, revision):
        try:
            with self._lock,self.store.lock:
                if self._research_busy():raise ValueError('请等待当前科研任务结束后再删除成果')
                report=self._research_report(ident)
                if report['revision']!=revision:raise ValueError('成果已变化，请重新确认')
                paths=[self.store.root/'research-reports'/(ident+'.json'),self.store.root/'research-images'/(ident+'.png')]
                paths.extend((self.store.root/'research-exports').glob(ident+'-*'))
                for path in paths:path.resolve().relative_to(self.store.root.resolve())
                for path in paths:path.unlink(missing_ok=True)
                self.store.write('research_reports',[r for r in self.store.read('research_reports',[]) if r['id']!=ident])
                return {'ok':True}
        except (ValueError,OSError) as exc:return {'ok':False,'msg':str(exc)}

    def _close_research(self):
        self._research_retention_stop.set()
        with self._lock:
            for job in self._research_jobs.values():job['cancel'].set()
