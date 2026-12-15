"""Age-based cleanup of internal research artifacts, never source papers."""
from __future__ import annotations
import threading
import time


class ResearchRetentionMixin:
    def _init_research_retention(self):
        self._research_retention_stop=threading.Event()
        self.research_cleanup(False)
        def maintain():
            while not self._research_retention_stop.wait(3600):
                self.research_cleanup(False)
        threading.Thread(target=maintain,daemon=True,name='research-retention').start()

    def _research_retention(self):
        state=self.store.read('research_retention',{})
        return {'days':state.get('days',30),'last_check':state.get('last_check',0),
                'last_removed':state.get('last_removed',0)}

    def research_retention_save(self, days):
        if type(days) is not int or days not in (0,30,90,180):
            return {'ok':False,'msg':'请选择 30、90、180 天或永久保留'}
        with self._lock,self.store.lock:
            state=self._research_retention();state['days']=days;state['last_check']=0
            self.store.write('research_retention',state)
        return {'ok':True,'retention':state}

    def research_keep_report(self, ident, revision, keep):
        try:
            if type(keep) is not bool:raise ValueError('保留状态无效')
            with self._lock,self.store.lock:
                report=self._research_report(ident)
                if report['revision']!=revision:raise ValueError('成果已变化，请刷新后重试')
                report['keep']=keep
                self._research_save(report)
                return {'ok':True,'report':report}
        except (ValueError,OSError) as exc:return {'ok':False,'msg':str(exc)}

    def research_cleanup(self, force=True):
        """Check daily; defer all cleanup while a research workflow is active."""
        try:
            with self._lock,self.store.lock:
                state=self._research_retention();now=time.time()
                if self._research_busy():return {'ok':True,'removed':0,'deferred':True,'retention':state}
                if not force and now-state['last_check']<86400:
                    return {'ok':True,'removed':0,'retention':state}
                cutoff=int((now-state['days']*86400)*1e9);removed=0;errors=[]
                if state['days']:
                    for row in list(self.store.read('research_reports',[])):
                        try:
                            report=self._research_report(row['id'])
                            timestamp=max(report.get('updated',0),report.get('last_opened',0))
                            # Missing timestamps are preserved rather than assumed old.
                            if report.get('keep') or not timestamp or timestamp>=cutoff:continue
                            result=self.research_delete_report(report['id'],report['revision'])
                            if result['ok']:removed+=1
                            else:errors.append(result['msg'])
                        except (ValueError,OSError,KeyError,TypeError) as exc:errors.append(str(exc))
                state.update(last_check=now,last_removed=removed)
                self.store.write('research_retention',state)
                return {'ok':True,'removed':removed,'errors':errors,'retention':state}
        except (ValueError,OSError,TypeError) as exc:return {'ok':False,'msg':'成果清理失败：'+str(exc)}
