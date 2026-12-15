"""Local, explicit resume for research jobs. Never persist clients, events or credentials."""
from contextvars import ContextVar
import hashlib
import json
import logging
import math
import re
import shutil
import time
import uuid

RESUME = ContextVar('research_resume', default=None)
PARENT = ContextVar('research_parent', default=None)
ROOT = 'research-checkpoints/'
VERSION = 1


def digest(value):
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def fingerprint(owner, ids, kind, args):
    cfg = owner._connection_config()
    settings = [getattr(cfg, k, None) for k in ('base_url', 'model', 'llm_thinking',
                'llm_reasoning_effort', 'llm_max_tokens', 'context_budget_tokens')]
    if kind in ('report','pipeline') and args[0] in ('translate','bilingual'):
        from .research_translation import glossary
        settings.append(('translation-v3', glossary(owner.store)[1]))
    if kind in ('report','pipeline') and args[0] in ('qa','compare','review','team','claim'):
        from .research_translation import glossary
        from .research_retrieval import VERSION as retrieval_version
        settings.append(('retrieval',retrieval_version,glossary(owner.store)[1]))
        if args[0] in ('team','claim'):
            from .research_agents import VERSION as team_version
            from .research_verification import VERSION as audit_version
            settings.append(('team',team_version,audit_version))
    papers = []
    for ident in ids:
        row = owner._paper_record(ident)
        papers.append((ident, row['revision'], digest(row['blocks']), row['title'], row.get('metadata')))
    return digest([VERSION, kind, args, settings, papers])


def load_part(job, name, inputs):
    cp = job.get('_checkpoint')
    if not cp:
        return None
    key = digest([cp.signature, name, inputs])
    try:
        data = cp.store.read(cp.path + '/' + key, None)
        if isinstance(data, dict) and data.get('value') is not None and digest([key, data['value']]) == data['checksum']:
            job['cache_hits'] = job.get('cache_hits', 0) + 1
            return data['value']
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        logging.warning('Skipped unreadable research checkpoint part')
    return None


def save_part(job, name, inputs, value, progress=False):
    cp = job.get('_checkpoint')
    if not cp:
        return
    key = digest([cp.signature, name, inputs])
    cp.store.write(cp.path + '/' + key, {'value': value, 'checksum': digest([key, value])})
    if progress:
        cp.row['done'] = max(cp.row['done'], progress)
        cp.flush()


def save_stage(job, name, report, progress):
    save_part(job, 'stage', name, [report['id'], report['revision']], progress)


def load_stage(owner, job, name):
    ref = load_part(job, 'stage', name)
    if ref is None:
        return None
    if isinstance(ref, list) and len(ref) == 2 and all(isinstance(v, str) and v for v in ref):
        try:
            report = owner._research_report(ref[0])
            if isinstance(report, dict) and report.get('id') == ref[0] and report.get('revision') == ref[1]:
                return report
        except (OSError, ValueError, KeyError, RecursionError):
            pass
    job['cache_hits'] -= 1
    return None


def _valid_manifest(row):
    # Checksums detect changed bytes, not incompatible state or invalid accounting.
    kind, args, ids = row['kind'], row['args'], row['ids']
    arity = {'graph': 1, 'reading': 8, 'report': 6, 'pipeline': 6, 'multi': 4}
    if not isinstance(args, list) or len(args) != arity.get(kind):
        return False
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) and i for i in ids):
        return False
    if kind in ('graph', 'reading'):
        if ids != [args[0]]:
            return False
    elif ids != args[0 if kind == 'multi' else 1]:
        return False
    return (row['status'] in ('running', 'failed', 'interrupted', 'cancelled', 'completed')
            and all(isinstance(row[k], str) for k in ('label', 'error', 'signature'))
            and all(type(row[k]) is int and row[k] >= 0 for k in ('used', 'done', 'total'))
            and type(row['updated']) in (int, float) and math.isfinite(row['updated']))


def read_manifest(store, ident):
    if not isinstance(ident, str) or not re.fullmatch('[0-9a-f]{32}', ident):
        return None
    try:
        row = store.read(ROOT + ident + '/state', None)
        if not isinstance(row, dict) or row.get('id') != ident:
            return None
        checksum = row.pop('checksum', None)
        if checksum != digest(row) or row['version'] != VERSION or not _valid_manifest(row):
            return None
        return row
    except (OSError, ValueError, KeyError, TypeError, RecursionError, OverflowError):
        return None


def discard(store, ident):
    if not re.fullmatch('[0-9a-f]{32}', ident):
        raise ValueError('断点标识无效')
    folder = store.root / ROOT / ident
    folder.resolve().relative_to(store.root.resolve())
    if folder.is_dir():
        shutil.rmtree(folder)


class Checkpoint:
    def __init__(self, owner, job, spec):
        self.store = owner.store
        kind, args, label, total = spec
        ids = job.get('paper_ids') or [job['paper_id']]
        self.signature = fingerprint(owner, ids, kind, args)
        row = RESUME.get()
        if row is not None:
            if row['signature'] != self.signature:
                raise ValueError('论文、模型或任务设置已变化，请重新开始')
        else:
            row = {'id': uuid.uuid4().hex, 'version': VERSION, 'kind': kind, 'args': args,
                   'ids': ids, 'signature': self.signature, 'label': label, 'done': 0,
                   'total': total, 'used': 0}
        self.row = row
        self.path = ROOT + row['id']
        job.setdefault('request_budget', {})['used'] = row['used']
        job['model_requests'] = row['used']
        job['checkpoint_id'] = row['id']
        row.update(status='running', error='')
        self.flush()

    def flush(self):
        self.row['updated'] = time.time()
        self.store.write(self.path + '/state', {**self.row, 'checksum': digest(self.row)})

    def charge(self, count):
        previous = self.row['used']
        self.row['used'] = count
        try:
            self.flush()
        except Exception:
            self.row['used'] = previous
            raise

    def finish(self, job):
        self.row.update(status=job['status'], used=job['request_budget']['used'])
        if job['status'] == 'failed':
            self.row['error'] = '上次执行失败，已保留通过校验的部分。'
        self.flush()
        if job['status'] == 'completed':
            discard(self.store, self.row['id'])
            # A fresh completion supersedes failed attempts for this exact reading
            # request. Graphs retain their original per-paper replacement semantics.
            if self.row['kind'] in ('graph','reading'):
                for path in (self.store.root / ROOT).glob('*/state.json'):
                    older = read_manifest(self.store, path.parent.name)
                    if (older and older['kind']==self.row['kind'] and older['ids']==self.row['ids']
                            and (older['kind']=='graph' or older['signature']==self.signature)):
                        discard(self.store, older['id'])


def attach(owner, job, spec):
    if spec is None:
        return
    parent = PARENT.get()
    cp = parent['_checkpoint'] if parent else Checkpoint(owner, job, spec)
    job.update(_checkpoint=cp, _checkpoint_charge=cp.charge, _child=bool(parent), cache_hits=0)


def finish(job):
    if job.get('_checkpoint') and not job.get('_child'):
        try:
            job['_checkpoint'].finish(job)
        except OSError:
            logging.warning('Research checkpoint cleanup failed')
            job['warning'] = '断点状态未能更新，请检查磁盘空间及写入权限。'
    job.pop('_checkpoint_charge', None)
    job.pop('_checkpoint', None)


class ResearchCheckpointMixin:
    def _checkpoints(self, startup=False):
        for path in (self.store.root / ROOT).glob('*/state.json'):
            row = read_manifest(self.store, path.parent.name)
            if not row:
                continue
            if startup:
                try:
                    if row['status'] == 'completed' or time.time() - row['updated'] > 7 * 86400:
                        discard(self.store, row['id'])
                        continue
                    if row['status'] == 'running':
                        row['status'] = 'interrupted'
                        self.store.write(ROOT + row['id'] + '/state', {**row, 'checksum': digest(row)})
                except OSError:
                    logging.warning('Unable to maintain a research checkpoint')
            yield row

    def _resume_list(self, paper_id=None, reader=False, reader_info=None):
        items = []
        for row in sorted(self._checkpoints(), key=lambda r: r['updated'], reverse=True):
            if row['status'] not in ('failed', 'interrupted', 'cancelled'):
                continue
            if row['kind'] == 'reading':
                if reader and row['ids'] == [paper_id]:
                    args=row.get('args')
                    if (not isinstance(args,list) or len(args)!=8 or not isinstance(args[1],dict)
                            or args[0]!=paper_id or args[1].get('paper_id')!=paper_id):
                        continue
                    if reader_info is not None and (args[6]!=reader_info['token'] or (
                            args[2] in ('translate','parallel') and args[7]!=reader_info['glossary'])):
                        continue
                    items.append({**{k: row[k] for k in ('id', 'label', 'status', 'done', 'total', 'used')},
                                  'anchor': row['args'][1], 'operation': row['args'][2],
                                  'language': row['args'][3], 'question': row['args'][4], 'parent': row['args'][5]})
                continue
            if reader:
                continue
            if (row['kind'] == 'graph') != bool(paper_id) or (paper_id and paper_id not in row['ids']):
                continue
            items.append({k: row[k] for k in ('id', 'label', 'status', 'done', 'total', 'used', 'error')})
        return items

    def _drop_checkpoints(self, ident, graph_only=False):
        for row in list(self._checkpoints()):
            if ident in row['ids'] and (not graph_only or row['kind'] == 'graph'):
                discard(self.store, row['id'])

    def research_resume(self, ident, restart=False):
        try:
            with self._lock:
                row = read_manifest(self.store, ident)
                if not row or row['status'] not in ('failed', 'interrupted', 'cancelled'):
                    raise ValueError('断点不可用，请刷新后重试')
                if self._research_busy() or any(j['status'] in ('running', 'cancelling') for j in self._paper_jobs.values()):
                    raise ValueError('请先结束正在运行的科研任务')
                if type(restart) is not bool:
                    raise ValueError('重启参数无效')
                kind, args = row['kind'], row['args']
                if kind == 'graph':
                    paper = self._paper_record(row['ids'][0])
                    if paper.get('graph') and restart:
                        raise ValueError('存在已保存图谱，请使用原图谱页面的确认覆盖选项重新生成')
                start = {'graph': self.paper_generate, 'reading': self.paper_read, 'report': self.research_run,
                         'pipeline': self.research_pipeline, 'multi': self.research_multi_run}[kind]
                token = RESUME.set(None if restart else row)
                try:
                    result = start(*args)
                finally:
                    RESUME.reset(token)
                if restart and result.get('ok'):
                    try:
                        discard(self.store, ident)
                    except OSError:
                        logging.warning('Old checkpoint could not be removed')
                return result
        except (ValueError, TypeError, OSError, KeyError) as exc:
            return {'ok': False, 'msg': str(exc)}
