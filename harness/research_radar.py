"""Opt-in local digest. Only the subscription topic is sent to arXiv."""
import logging
import threading
import time
import uuid

from .research_recommendation import paper_key, rank_candidates


class ResearchRadarMixin:
    def _init_radar(self):
        self._radar_stop = threading.Event()
        self._radar_fetching = threading.Lock()
        self._radar_thread = None
        if self.store.read('research_radar', {}).get('enabled'):
            self._start_radar()

    def _start_radar(self):
        with self._lock:
            if not self._radar_thread or not self._radar_thread.is_alive():
                self._radar_thread = threading.Thread(target=self._radar_loop, daemon=True, name='research-radar')
                self._radar_thread.start()

    def _radar_loop(self):
        while not self._radar_stop.wait(30):
            try:
                self._radar_refresh(self._radar_stop, scheduled=True)
            except Exception:
                logging.warning('Could not refresh local research digest')

    def research_radar(self):
        row = self.store.read('research_radar', {})
        return {'ok':True, 'digest':{k:v for k,v in row.items() if k not in ('seen','revision')},
                'refreshing':self._radar_fetching.locked()}

    def research_radar_save(self, topic, days, enabled):
        if not isinstance(topic,str) or not 1 <= len(topic.strip()) <= 160 or type(days) is not int or days not in (1,7) or type(enabled) is not bool:
            return {'ok':False,'msg':'请填写 1–160 字的公开检索主题并选择每日或每周'}
        with self.store.lock:
            topic = topic.strip()
            row = self.store.read('research_radar', {})
            if row.get('topic') != topic:
                row = {}
            row.update(topic=topic, days=days, enabled=enabled, revision=uuid.uuid4().hex,
                       due=time.time() if enabled else 0)
            self.store.write('research_radar',row)
        if enabled:
            self._start_radar()
        return self.research_radar()

    def research_radar_refresh(self):
        if not self.store.read('research_radar', {}).get('topic'):
            return {'ok':False,'msg':'请先保存订阅主题'}
        def run(job):
            job['progress']='科研雷达 · 检索最新公开摘要并在本机排序'
            if not self._radar_refresh(job['cancel']):
                raise ValueError('正在刷新或订阅已变更，请查看最新简报')
            return self.research_radar()
        return self._research_start('radar',run)

    def _radar_refresh(self,cancel,scheduled=False):
        if cancel.is_set() or not self._radar_fetching.acquire(blocking=False):
            return False
        try:
            row = self.store.read('research_radar', {})
            if not row.get('topic') or (scheduled and (not row.get('enabled') or row['due']>time.time())):
                return False
            try:
                items = self._arxiv_candidates(row['topic'],True,cancel)
                if cancel.is_set():return False
                library = self._interest_library()
                ranked = rank_candidates(items,library,row['topic'],self.store.read('research_feedback',{}),
                                         self.store.read('research_engagement',{}),True)
                seen = dict.fromkeys(row.get('seen',[]))
                fresh = []
                for item in ranked:
                    key = paper_key(item['id'])
                    if key in seen or item['in_library'] or item.get('feedback') == -1:
                        continue
                    seen[key] = None
                    fresh.append({k:item.get(k) for k in ('id','title','published','why','code_urls','content_excerpt')})
                old = row.get('items',[])
                excluded = {p.get('arxiv_id') for p in library}
                feed = fresh + [i for i in old if paper_key(i['id']) not in excluded]
                row.update(items=feed[:30],seen=list(seen)[-1000:],new_count=len(fresh),updated=time.time(),error='')
                delay = row['days']*86400
            except Exception:
                if cancel.is_set():return False
                row.update(error='本次刷新失败，保留上一次简报；请检查网络或稍后重试。', new_count=0)
                delay = 3600
            with self.store.lock:
                if cancel.is_set() or self.store.read('research_radar',{}).get('revision') != row['revision']:
                    return False
                row['due'] = time.time()+delay if row['enabled'] else 0
                self.store.write('research_radar',row)
            return True
        finally:
            self._radar_fetching.release()
