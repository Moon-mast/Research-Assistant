"""Thirty-paper local networks, bounded synthesis and dated novelty checks."""
import copy
from . import research_checkpoint as checkpoint
import hashlib
import json
import re
import time
import uuid
import xml.etree.ElementTree as ET
from urllib.parse import urlencode
from .research_budget import MAX_PAPERS,MAX_REQUESTS,pack_rows,merge_reports,report_rows,clip_utf8
from .research_graph import citation_network,future_sources,year_of
from .research_core import validate_report


class ResearchMultiMixin:
    @staticmethod
    def _multi_snapshot_key(report):
        # Compare the actual saved result, including evidence and manual edits.
        payload={k:v for k,v in report.items() if k not in ('id','revision','updated','last_opened','keep','auto_exports')}
        return hashlib.sha256(json.dumps(payload,ensure_ascii=False,sort_keys=True).encode('utf-8')).hexdigest()

    def _multi_duplicate_candidates(self):
        saved=[self._research_report(row['id']) for row in self.store.read('research_reports',[])]
        protected={ident for report in saved for ident in report.get('stage_reports',[])}
        groups={}
        for report in saved:
            if report.get('workflow')=='multi-network':groups.setdefault(self._multi_snapshot_key(report),[]).append(report)
        duplicates=[]
        for group in groups.values():
            group.sort(key=lambda r:(bool(r.get('keep') or r['id'] in protected),r.get('updated',0)),reverse=True)
            duplicates.extend({'id':r['id'],'revision':r['revision']} for r in group[1:] if not r.get('keep') and r['id'] not in protected)
        return duplicates

    def research_multi_cleanup(self, expected=None):
        try:
            with self._lock,self.store.lock:
                if self._research_busy():raise ValueError('请等待当前科研任务结束后再清理')
                candidates=self._multi_duplicate_candidates()
                if expected is None:return {'ok':True,'items':candidates,'count':len(candidates)}
                if expected!=candidates:raise ValueError('图谱列表已变化，请重新预览清理')
                removed=0
                for row in candidates:
                    result=self.research_delete_report(row['id'],row['revision'])
                    if not result['ok']:raise ValueError(result['msg'])
                    removed+=1
                return {'ok':True,'removed':removed}
        except (ValueError,OSError,TypeError,KeyError) as exc:return {'ok':False,'msg':str(exc)}

    def research_multi_preview(self,ids,topic='',latest=True,full=True):
        try:
            if not isinstance(ids,list) or not 2<=len(set(ids))<=MAX_PAPERS:raise ValueError('多论文图谱请选择 2–30 篇论文')
            if len(str(topic))>600:raise ValueError('研究方向请控制在 600 字以内')
            if full and latest and not str(topic).strip():raise ValueError('请填写研究方向，用于检索近期工作；或关闭联网核对')
            papers=[self._paper_record(i) for i in dict.fromkeys(ids)]
            identities=[p['arxiv_id'] for p in papers if p.get('arxiv_id')]
            if len(identities)!=len(set(identities)):raise ValueError('所选论文含相同 arXiv 编号的多个版本，请先选择保留版本或取消多余版本，避免重复计数')
            sources=[{'paper_id':p['id'],'paper_title':p['title'],**b} for p in papers for b in p['blocks']]
            # Reserve enough space for schema, task and graph-derived context.
            limit=self._research_prompt_limit()-2600-len(str(topic).encode('utf-8'))
            if limit<1500:raise ValueError('模型上下文预算过小，无法进行多论文分层综合')
            chunks=pack_rows(sources,limit)
            future,coverage=future_sources(papers);future_batches=pack_rows(future,limit)
            upper=(max(1,2*len(chunks)-1)+max(1,2*(len(future_batches)+60)-1)+360) if full else 0
            if upper>MAX_REQUESTS:raise ValueError(f'预计超过 {MAX_REQUESTS} 次模型调用，请减少论文或先使用图谱模式')
            return {'ok':True,'papers':len(papers),'requests':upper,'latest_requests':4 if full and latest else 0,
                'request_cap':MAX_REQUESTS,'input_bytes_limit':self._research_prompt_limit(),'future_coverage':coverage,
                'note':'上面为正常分层调用估算，不含恢复请求；连接重试、JSON 格式恢复与兼容性降级均计入任务总上限，每块最多 3 次实际请求。引用图谱不调用模型。未找到的 Future Work 不会伪称已覆盖。'}
        except (ValueError,TypeError,OSError) as exc:return {'ok':False,'msg':str(exc)}

    def _multi_latest(self,topic,cancel=None):
        from .research_discovery import ARXIV_ID,ArxivRedirect,build_opener
        from .research_network import fetch_metadata
        params={'search_query':'all:"'+topic.strip().replace('"',' ')+'"','start':0,'max_results':10,'sortBy':'submittedDate','sortOrder':'descending'}
        errors=[]
        for host in ('export.arxiv.org','arxiv.org'):
            try:
                with self._research_search_lock:
                    wait=max(0,3-(time.monotonic()-self._research_last_search))
                    if wait and cancel is None:time.sleep(wait)
                    elif wait and cancel.wait(wait):raise InterruptedError('已取消检索')
                    try:raw=fetch_metadata('https://'+host+'/api/query?'+urlencode(params),build_opener(ArxivRedirect()),attempts=1,cancel=cancel)
                    finally:self._research_last_search=time.monotonic()
                root=ET.fromstring(raw);ns={'a':'http://www.w3.org/2005/Atom'};rows=[]
                for entry in root.findall('a:entry',ns):
                    ident=entry.findtext('a:id','',ns).split('/abs/')[-1]
                    if not ARXIV_ID.fullmatch(ident):continue
                    rows.append({'paper_id':'arxiv:'+ident,'paper_title':' '.join(entry.findtext('a:title','',ns).split()),
                        'id':'abstract','page':0,'text':' '.join(entry.findtext('a:summary','',ns).split())[:6000],
                        'published':entry.findtext('a:published','',ns)[:10],'url':'https://arxiv.org/abs/'+ident,'kind':'latest_abstract','source':'arxiv'})
                if rows:return rows
                errors.append('arXiv 未返回相关结果');break
            except Exception as exc:errors.append(str(exc))
        try:
            data=json.loads(fetch_metadata('https://huggingface.co/api/papers/search?'+urlencode({'q':topic[:250],'limit':100}),cancel=cancel))
            if not isinstance(data,list):raise ValueError('备用检索返回格式异常')
            rows=[]
            for item in data:
                paper=item.get('paper',item);ident=str(paper.get('id',''))
                if not ARXIV_ID.fullmatch(ident):continue
                rows.append({'paper_id':'arxiv:'+ident,'paper_title':str(paper.get('title','')),'id':'abstract','page':0,
                    'text':str(paper.get('summary',''))[:6000],'published':str(paper.get('publishedAt',''))[:10],
                    'url':'https://huggingface.co/papers/'+ident,'kind':'latest_abstract','source':'huggingface-search',
                    'retrieval_note':'arXiv 不可用或无结果；补充来源为 Hugging Face 相关性检索返回样本，按日期排序，不保证覆盖最新工作。'})
            rows.sort(key=lambda r:r['published'],reverse=True)
            return rows[:10]
        except Exception as exc:errors.append(str(exc))
        raise OSError('近期工作检索未完成：'+errors[-1])

    def research_multi_run(self,ids,topic='',latest=True,full=True):
        plan=self.research_multi_preview(ids,topic,latest,full)
        if not plan['ok']:return plan
        with self._lock:
            if self._research_busy():return {'ok':False,'msg':'请先结束当前科研任务'}
            papers=copy.deepcopy([self._paper_record(i) for i in dict.fromkeys(ids)])
            def run(job):
                from .research_workspace import SCHEMA
                from .research_export import render_citation_graph
                report=self._multi_graph_report(papers,job,plan['future_coverage'])
                if report is None:return None
                graph=report['citation_graph']
                graph_report=report['id']
                if not full:return {'report_id':graph_report}
                core=[{'title':clip_utf8(n['label'],48),'year':n['year'],'in_degree':n['in_degree'],'pagerank':round(n['rank'],5)} for n in sorted(graph['nodes'],key=lambda n:n['rank'],reverse=True)[:3]]
                context='研究方向：'+str(topic)+'；局部核心候选（不得称为领域权威）：'+json.dumps(core,ensure_ascii=False)
                if job['cancel'].is_set():return None
                saved = checkpoint.load_stage(self, job, 'review')
                if saved:
                    review_report = saved['id']
                else:
                    prefix=SCHEMA+'\n'+context+'\n请简短概括资料的问题、方法、结果及局限，说明时间演进。最多两段，每段200字，每段最多两条证据。\n资料：'
                    sources=[{'paper_id':p['id'],'paper_title':p['title'],'year':year_of(p),**b} for p in papers for b in p['blocks']]
                    batches=pack_rows(sources,self._research_prompt_limit()-len(prefix.encode('utf-8'))-100);results=[]
                    for index,batch in enumerate(batches,1):
                        job['progress']=f'综述分块 {index}/{len(batches)} · 已调用 {job.get("model_requests",0)} 次'
                        prompt = prefix+json.dumps(batch,ensure_ascii=False)
                        part = checkpoint.load_part(job, 'review', prompt)
                        if part is None:
                            part = validate_report(self._research_call(prompt,job),sources)
                            checkpoint.save_part(job, 'review', prompt, part)
                        results.append(part)
                    review=self._research_reduce(results,sources,job,'生成这个局部文献集合的简短综述。'+context) if len(results)>1 else results[0]
                    review['title']='简短综述';review_report=self._save_multi_stage(review,papers,'multi-review',graph,report['scope'],job)
                    checkpoint.save_stage(job, 'review', self._research_report(review_report), 1)
                if job['cancel'].is_set():return None
                saved = checkpoint.load_stage(self, job, 'future')
                if saved:
                    future_report = saved['id']
                    check = saved['latest_check']
                    coverage = plan['future_coverage']
                    future_scope = saved['scope']
                else:
                    future,coverage=future_sources(papers);latest_rows=[];check={'topic':topic,'checked_at':time.time(),'status':'disabled','papers':[]}
                    if latest:
                        job['progress']='检索近期论文摘要，核对已尝试方向'
                        try:
                            latest_rows=self._multi_latest(topic,job['cancel']);check.update(status=('partial' if latest_rows[0].get('source')=='huggingface-search' else 'completed') if latest_rows else 'no_results',papers=latest_rows)
                            if latest_rows:check['warning']=latest_rows[0].get('retrieval_note','')
                        except OSError as exc:check.update(status='failed',error=str(exc))
                    future_result=None
                    if future:
                        check_status=check['status']
                        instructions=SCHEMA+'\n'+context+'\n先列出近期工作已尝试的做法，再提出仍需验证的差异方向。依据 Future Work/局限和论文年份，具体写出与近期工作的区别、可行性、验证实验。已有做法不当成新 idea；所有新方向 origin=proposal 且必须引用库内原文。近期证据仅摘要，不能保证新颖性。联网状态：'+check_status+'。最多两段，每段200字。\n资料：'
                        all_sources=future+latest_rows;pieces=pack_rows(all_sources,self._research_prompt_limit()-len(instructions.encode('utf-8'))-100);parts=[]
                        for index,batch in enumerate(pieces,1):
                            job['progress']=f'未来方向与已尝试工作核对 {index}/{len(pieces)}'
                            prompt = instructions+json.dumps(batch,ensure_ascii=False)
                            checked = checkpoint.load_part(job, 'future', prompt)
                            if checked is None:
                                checked = validate_report(self._research_call(prompt,job),all_sources,creative=True)
                                checkpoint.save_part(job, 'future', prompt, checked)
                            # Ungrounded proposals are not accepted as research directions.
                            for section in checked['sections']:section['paragraphs']=[p for p in section['paragraphs'] if p['refs']]
                            parts.append(checked)
                        future_result=self._research_reduce(parts,all_sources,job,'综合已尝试做法和差异化的待验证方向，不能宣称已排除所有最新工作。'+context,creative=True) if len(parts)>1 else parts[0]
                        future_result['title']='未来方向与近期工作核对'
                        future_result,audits=self._multi_audit(future_result,future+latest_rows,latest_rows,job)
                        check['audits']=audits
                    else:
                        future_result={'title':'未来方向','sections':[{'heading':'资料缺口','paragraphs':[{'text':'未检测到明确 Future Work 或局限章节，未据此编造未来方向。','refs':[],'proposal':False}],'table':None,'code':''}],'citations':[],'rejected':0}
                    future_scope=['近期核对状态：'+check['status']+'；检索最多 10 篇摘要，失败时可回退到相关性检索样本，不代表穷尽最新工作。'+check.get('warning',''),'Future Work/局限检测：'+str(sum(r['found'] for r in coverage))+'/'+str(len(coverage))+' 篇；未知年份保持未知。']
                    future_report=self._save_multi_stage(future_result,papers,'multi-future',graph,future_scope,job,check)
                    checkpoint.save_stage(job, 'future', self._research_report(future_report), 2)
                combined_key = [graph_report, review_report, future_report]
                combined = checkpoint.load_stage(self, job, combined_key)
                if not combined:
                    combined=merge_reports([self._research_report(graph_report),self._research_report(review_report),self._research_report(future_report)],f'{len(papers)} 篇论文图谱 · 综述与未来方向')
                    combined.update(id=uuid.uuid4().hex,workflow='multi-study',paper_ids=[p['id'] for p in papers],citation_graph=graph,
                        stage_reports=[graph_report,review_report,future_report],scope=report['scope']+future_scope+['逐字引句只保证文本匹配，不保证语义和实验结论正确，请核对全文。','实际模型调用：'+str(job.get('model_requests',0))+'；长文按分块和分层摘要处理。'],latest_check=check,future_coverage=coverage)
                    if job['cancel'].is_set():return None
                    self._research_save(combined);render_citation_graph(graph,self.store.root/'research-images'/(combined['id']+'.png'))
                    checkpoint.save_stage(job, combined_key, combined, 3)
                exports={}
                for fmt in ('pdf','docx'):
                    if job['cancel'].is_set():return None
                    exported=self.research_export(combined['id'],fmt)
                    if not exported['ok']:raise ValueError(exported['msg']+'；已有阶段成果已保存，可手动导出')
                    exports[fmt]=exported['path']
                self._remember_exports(combined,exports)
                return {'report_id':combined['id'],'exports':exports,'model_requests':job.get('model_requests',0)}
            spec = ('multi', [ids,topic,latest,full], '多篇综述与未来方向', 3) if full else None
            return self._research_start('multi-study' if full else 'multi-network',run,ids,spec)

    def _multi_graph_report(self,papers,job,coverage=None):
        graph=citation_network(papers);source_map={p['id']:p for p in papers}
        sections=[{'heading':'局部网络指标','paragraphs':[{'text':graph['note'],'refs':[],'proposal':False}],
                    'table':{'computed':True,'columns':['论文','年份','局部被引/引用','PageRank','有向介数','角色'],
                'rows':[{'cells':[n['label'],str(n['year'] or '未知'),f"{n['in_degree']}/{n['out_degree']}",f"{n['rank']:.6f}",f"{n['betweenness']:.6f}",n['role']],'refs':[]} for n in sorted(graph['nodes'],key=lambda n:n['rank'],reverse=True)]},'code':''}]
        report={'title':f'{len(papers)} 篇论文局部引用图谱','workflow':'multi-network','paper_ids':[p['id'] for p in papers],
            'sections':sections,'citations':[],'citation_graph':graph,
            'scope':[f"已解析 {len(papers)} 篇论文；{graph['reference_coverage']} 篇检测到参考文献区，匹配 {len(graph['edges'])} 条内部引用。",graph['note']],
            'id':uuid.uuid4().hex,'future_coverage':coverage or future_sources(papers)[1]}
        for paper in papers:
            if paper.get('ocr_pages'):report['scope'].append(paper['title']+'：'+str(len(paper['ocr_pages']))+' 页来自 OCR，引用和数值需核对扫描原页。')
            if paper.get('blank_pages'):report['scope'].append(paper['title']+'：'+str(len(paper['blank_pages']))+' 页仍无文本，引用匹配与综述不覆盖这些页面。')
        for edge in graph['edges']:
            block=next(b for b in source_map[edge['source']]['blocks'] if b['id']==edge['block_id'])
            ref='S'+str(len(report['citations'])+1)
            report['citations'].append({'ref':ref,'paper_id':edge['source'],'title':source_map[edge['source']]['title'],'page':edge['page'],'block_id':edge['block_id'],'quote':edge['quote']})
            report['sections'].append({'heading':'引用证据','paragraphs':[{'text':source_map[edge['source']]['title']+' → '+source_map[edge['target']]['title'],'refs':[ref],'proposal':False}],'table':None,'code':''})
        from .research_export import render_citation_graph
        if job['cancel'].is_set():return None
        with self.store.lock:
            key=self._multi_snapshot_key(report)
            for row in sorted(self.store.read('research_reports',[]),key=lambda r:r.get('updated',0),reverse=True):
                if row.get('workflow')!='multi-network':continue
                saved=self._research_report(row['id'])
                if self._multi_snapshot_key(saved)==key:
                    saved['last_opened']=time.time_ns()
                    self.store.write('research-reports/'+saved['id'],saved)
                    return saved
        render_citation_graph(graph,self.store.root/'research-images'/(report['id']+'.png'))
        self._research_save(report)
        return report

    def _save_multi_stage(self,report,papers,workflow,graph,scope,job,check=None):
        if job['cancel'].is_set():raise ValueError('任务已取消；已完成阶段保留')
        report.update(workflow=workflow,paper_ids=[p['id'] for p in papers],citation_graph=graph,scope=list(scope),model_requests=job.get('model_requests',0))
        if check is not None:report['latest_check']=check
        self._research_save(report)
        return report['id']

    def _multi_audit(self,report,sources,latest,job):
        """Remove directions explicitly covered by retrieved evidence; keep uncertainty visible."""
        audits=[];removed=[];seen=0
        for section in report['sections']:
            retained=[]
            for paragraph in section['paragraphs']:
                if not paragraph.get('proposal'):retained.append(paragraph);continue
                local_refs={c['ref'] for c in report['citations'] if not c['paper_id'].startswith('arxiv:')}
                if not local_refs.intersection(paragraph['refs']):continue
                seen+=1
                if seen>6:continue
                status='unchecked';matching=None
                if latest and len(paragraph['text'].encode('utf-8'))<=800:
                    prefix='核对候选方向是否已被提供的近期摘要明确尝试。不能仅因关键词重合判定。返回严格 JSON：{"verdict":"already_attempted","reason":"说明","evidence":[{"paper_id":"提供的论文ID","block_id":"abstract","quote":"原文引句"}]}；verdict 可选 already_attempted、not_found、uncertain。already_attempted 必须逐字引用摘要证据；not_found 不代表证明新颖。候选方向：'+paragraph['text'][:800]+'\n资料：'
                    verdicts=[]
                    for batch in pack_rows(latest,self._research_prompt_limit()-len(prefix.encode('utf-8'))-100):
                        answer=self._research_call(prefix+json.dumps(batch,ensure_ascii=False),job)
                        verdict=answer.get('verdict','uncertain');verdicts.append(verdict)
                        if verdict=='already_attempted':
                            try:checked=validate_report({'title':'已尝试方向','sections':[{'heading':'近期已尝试，已从候选中移除','paragraphs':[{'text':str(answer.get('reason','已被近期工作尝试')),'evidence':answer.get('evidence',[])}]}]},latest)
                            except ValueError:checked=None
                            if checked and checked['citations']:matching=checked;status='already_attempted';break
                            verdicts[-1]='uncertain'
                    if status!='already_attempted':status='not_found_in_retrieved_abstracts' if verdicts and all(v=='not_found' for v in verdicts) else 'uncertain'
                if latest and len(paragraph['text'].encode('utf-8'))>800:status='uncertain'
                audits.append({'direction':paragraph['text'],'status':status,'evidence':matching['citations'] if matching else []})
                if matching:removed.append(matching)
                else:
                    paragraph['text']+='\n近期核对：'+{'unchecked':'未完成联网核对，暂存待核验。','uncertain':'现有摘要无法确定是否已被尝试，需要进一步查阅全文。','not_found_in_retrieved_abstracts':'检索摘要中未找到直接覆盖，仍不能证明新颖性。'}[status]
                    retained.append(paragraph)
            section['paragraphs']=retained
        return merge_reports([report]+removed,report['title']),audits
