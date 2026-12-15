"""One-click, cancellable research pipelines using existing evidence checks."""
import copy
from . import research_checkpoint as checkpoint
import time

PIPELINES={
 'reading':('论文精读',['parse','summary','diagram','ideas']),
 'review':('多篇综述',['compare','review','outline']),
 'bilingual':('双语阅读',['summary','translate']),
}

class ResearchPipelineMixin:
    def research_pipeline_preview(self,preset,ids,question='',first_page=1,last_page=0):
        try:
            name,stages=PIPELINES[preset];plans=[]
            for stage in stages:
                plan=self.research_preview(stage,ids,question or '比较方法、实验条件、证据与局限',first_page,last_page)
                if not plan['ok']:return plan
                plans.append({'stage':stage,**plan})
            from .research_budget import MAX_REQUESTS
            if sum(p['requests'] for p in plans)>MAX_REQUESTS:return {'ok':False,'msg':f'整个工作流预计超过 {MAX_REQUESTS} 次调用，请缩小页码范围'}
            return {'ok':True,'name':name,'stages':stages,'requests':sum(p['requests'] for p in plans),'plans':plans}
        except (KeyError,TypeError):return {'ok':False,'msg':'未知工作流'}

    def research_pipeline(self,preset,ids,question='',first_page=1,last_page=0,language='中文'):
        plan=self.research_pipeline_preview(preset,ids,question,first_page,last_page)
        if not plan['ok']:return plan
        def run(job):
            from .research_core import WORKFLOWS
            from .structured_output import PIPELINE_BUDGET
            completed=[]
            for index,stage in enumerate(plan['stages'],1):
                if job['cancel'].is_set():return None
                prefix=f"步骤 {index}/{len(plan['stages'])}：{WORKFLOWS[stage][0]}"
                saved = checkpoint.load_stage(self, job, stage)
                if saved:
                    completed.append(saved)
                    job['completed_reports'] = [r['id'] for r in completed]
                    continue
                parent = checkpoint.PARENT.set(job)
                token=PIPELINE_BUDGET.set(job['request_budget'])
                try:child=self.research_run(stage,ids,question or '比较方法、实验条件、证据与局限',first_page,last_page,'中英对照' if preset=='bilingual' else language)
                finally:
                    checkpoint.PARENT.reset(parent)
                    PIPELINE_BUDGET.reset(token)
                if not child['ok']:raise ValueError(child['msg'])
                job['child_job_id']=child['job_id']
                while True:
                    if job['cancel'].is_set():self.research_cancel(child['job_id'])
                    state=self.research_job(child['job_id'])['job'];job['progress']=prefix+' — '+state.get('progress','')
                    job['model_requests']=job['request_budget']['used']
                    if state['status'] not in ('running','cancelling'):break
                    time.sleep(.1)
                job['cache_hits'] += state.get('cache_hits', 0)
                if job['cancel'].is_set():return None
                if state['status']!='completed':raise ValueError(prefix+'失败：'+state.get('error','已取消')+'；已完成步骤成果保留')
                completed.append(self._research_report(state['result']['report_id']));job['completed_reports']=[r['id'] for r in completed]
                checkpoint.save_stage(job, stage, completed[-1], index)
            if job['cancel'].is_set():return None
            combined_key = [(r['id'],r['revision']) for r in completed]
            report = checkpoint.load_stage(self, job, combined_key)
            if not report:
                report={'title':plan['name']+' · '+completed[0]['title'],'workflow':'pipeline','paper_ids':list(ids),'sections':[],'citations':[],
                        'scope':['工作流：'+' → '.join(WORKFLOWS[s][0] for s in plan['stages'])], 'stage_reports':job['completed_reports']}
                for stage,result in zip(plan['stages'],completed):
                    mapping={}
                    for citation in result['citations']:
                        source=copy.deepcopy(citation);source['ref']='S'+str(len(report['citations'])+1);mapping[citation['ref']]=source['ref'];report['citations'].append(source)
                    for section in copy.deepcopy(result['sections']):
                        section['heading']=WORKFLOWS[stage][0]+' / '+section['heading']
                        for paragraph in section['paragraphs']:paragraph['refs']=[mapping[r] for r in paragraph['refs']]
                        if section.get('table'):
                            for row in section['table']['rows']:row['refs']=[mapping[r] for r in row['refs']]
                        report['sections'].append(section)
                    report['scope'].extend(result['scope'])
                with self._lock:
                    if job['cancel'].is_set():return None
                    self._research_save(report)
                checkpoint.save_stage(job, combined_key, report, len(completed))
            report['auto_exports']={}
            for fmt in ('pdf','docx'):
                if job['cancel'].is_set():return None
                job['progress']='整理成果并生成 '+fmt.upper()
                result=self.research_export(report['id'],fmt)
                if not result['ok']:raise ValueError(result['msg']+'；成果已保留，可手动重新导出')
                report['auto_exports'][fmt]=result['path']
            self._remember_exports(report,report['auto_exports'])
            return {'report_id':report['id'],'exports':report['auto_exports']}
        with self._lock:
            if self._research_busy():return {'ok':False,'msg':'请先结束当前科研任务再启动工作流'}
            return self._research_start('pipeline',run,ids, ('pipeline', [preset,ids,question,first_page,last_page,language], plan['name'],len(plan['stages'])))
