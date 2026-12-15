"""Reviewable duplicate-paper choices with revision and active-task guards."""
import copy
from difflib import SequenceMatcher
import hashlib
import json
from .research_core import tokens


MAX_DIFF_PAGES = 300
MAX_DIFF_BLOCKS = 1500
MAX_DIFF_CHARS = 300_000
MAX_DIFF_ITEMS = 80


def _diff_input(record):
    blocks = record['blocks']
    if (record['pages'] > MAX_DIFF_PAGES or len(blocks) > MAX_DIFF_BLOCKS or
            sum(len(b['text']) for b in blocks) > MAX_DIFF_CHARS):
        raise ValueError(f'版本比较每篇限 {MAX_DIFF_PAGES} 页、{MAX_DIFF_BLOCKS} 个文本块、{MAX_DIFF_CHARS} 字，请先选取较短版本')
    rows = [(b['page'], b['id'], ' '.join(b['text'].split())) for b in blocks if b['text'].strip()]
    if not rows:
        raise ValueError('有论文没有可比较的正文，请先核对原文或补做 OCR')
    info = {key: record.get(key) for key in ('id', 'revision', 'title', 'pages', 'version')}
    info['text_pages'] = len({row[0] for row in rows})
    return info, rows


def _excerpt(row, offset):
    if row is None:
        return None
    page, block_id, text = row
    start = max(0, offset - 60)
    end = start + 240
    return {'page': page, 'block_id': block_id,
            'text': ('…' if start else '') + text[start:end] + ('…' if end < len(text) else '')}


def _compare_blocks(left, right):
    # Match text independently of PDF page and extraction IDs so a new title page
    # doesn't turn the entire document into deletions and insertions.
    matcher = SequenceMatcher(None, [r[2] for r in left], [r[2] for r in right], autojunk=False)
    counts = dict(added=0, removed=0, changed=0, moved=0, unchanged=0)
    changes = []
    for tag, a, b, c, d in matcher.get_opcodes():
        for i in range(max(b - a, d - c)):
            old = left[a + i] if a + i < b else None
            new = right[c + i] if c + i < d else None
            if tag == 'equal':
                kind = 'unchanged' if old[0] == new[0] else 'moved'
            elif old is None:
                kind = 'added'
            elif new is None:
                kind = 'removed'
            else:
                kind = 'changed'
            counts[kind] += 1
            if kind == 'unchanged' or len(changes) >= MAX_DIFF_ITEMS:
                continue
            offset = 0
            if kind == 'changed':
                # Center the excerpt near the first difference, even in a long paragraph.
                for x, y in zip(old[2], new[2]):
                    if x != y:
                        break
                    offset += 1
            changes.append({'kind': kind, 'left': _excerpt(old, offset), 'right': _excerpt(new, offset)})
    total = sum(counts.values()) - counts['unchanged']
    return {'counts': counts, 'changes': changes, 'total': total, 'truncated': total > len(changes)}


class ResearchVersionsMixin:
    def research_version_diff(self, left_id, right_id):
        """Read two snapshots; neither resolve a group nor persist a report."""
        try:
            if left_id == right_id:
                raise ValueError('请选择两篇不同的论文')
            with self._lock, self.store.lock:
                left, a = _diff_input(self._paper_record(left_id))
                right, b = _diff_input(self._paper_record(right_id))
            return {'ok': True, 'left': left, 'right': right, **_compare_blocks(a, b),
                    'note': '按勾选顺序 A → B 比较提取文本，合并空白后按块对齐，替换区按顺序配对。'
                            '仅列差异摘录；无文本页、图片、版式不作比较。分块和 OCR 可能影响结果，请核对原页。'}
        except (ValueError, OSError, TypeError) as exc:
            return {'ok': False, 'msg': str(exc)}

    def _version_records(self):
        with self._lock:
            return [self._paper_record(p['id']) for p in self.papers_list()['items']]

    def _version_related(self,a,b):
        aa,bb=a.get('arxiv_id'),b.get('arxiv_id')
        if aa and bb:return (aa==bb,1.0 if aa==bb else 0.0)
        left=set(tokens(' '.join(p['text'] for p in a['blocks'][:3])))
        right=set(tokens(' '.join(p['text'] for p in b['blocks'][:3])))
        score=len(left&right)/max(1,len(left|right))
        return (score>=.85,round(score,3))

    def _research_similar(self,record):
        rows=[]
        for other in self._version_records():
            if other['id']==record['id']:continue
            match,score=self._version_related(record,other)
            if match:rows.append({'id':other['id'],'title':other['title'],'similarity':score,'version':other.get('version',0)})
        return rows

    def research_versions(self, include_resolved=False):
        try:
            with self._lock,self.store.lock:
                signature=tuple(sorted((r['id'],r['updated']) for r in self.papers_list()['items']))
                cached=getattr(self,'_research_version_cache',None)
                if cached and cached[0]==signature:groups=copy.deepcopy(cached[1])
                else:
                    records=self._version_records()
                    groups=[];pending=list(records)
                    while pending:
                        group=[pending.pop(0)];changed=True
                        while changed:
                            changed=False
                            for other in pending[:]:
                                if any(self._version_related(p,other)[0] for p in group):
                                    group.append(other);pending.remove(other);changed=True
                        if len(group)<2:continue
                        rows=[{k:p.get(k) for k in ('id','revision','title','pages','arxiv_id','version')} for p in group]
                        key=hashlib.sha256(json.dumps(sorted((p['id'],p['revision']) for p in group)).encode()).hexdigest()
                        arxiv={p.get('arxiv_id') for p in group};versions=[p.get('version',0) for p in group]
                        recommended='';reason='正文高度相似，可能是重复稿或不同版本；缺少可比较的明确版本号，请人工选择。'
                        if len(arxiv)==1 and None not in arxiv and all(versions):
                            newest=max(versions)
                            if versions.count(newest)==1:
                                recommended=group[versions.index(newest)]['id']
                                reason=f'相同 arXiv 编号，v{newest} 的版本号最高，建议保留；请核对是否需要旧版的图谱或批注。'
                        groups.append({'key':key,'papers':rows,'recommended_id':recommended,'reason':reason})
                    self._research_version_cache=(signature,copy.deepcopy(groups))
                resolved=self.store.read('research_version_choices',[])
                return {'ok':True,'groups':[g for g in groups if include_resolved or g['key'] not in resolved]}
        except (ValueError,OSError) as exc:return {'ok':False,'msg':str(exc)}

    def research_resolve_versions(self, key, revisions, keep_id=''):
        """Empty keep_id means retain all. Never delete an original imported PDF."""
        try:
            with self._lock,self.store.lock:
                groups=self.research_versions(True)
                if not groups['ok']:raise ValueError(groups['msg'])
                group=next((g for g in groups['groups'] if g['key']==key),None)
                if not group or revisions!={p['id']:p['revision'] for p in group['papers']}:raise ValueError('版本列表已变化，请刷新后重新选择')
                if keep_id and keep_id not in revisions:raise ValueError('保留版本不在本组中')
                if self._research_busy():raise ValueError('科研任务正在运行，请结束后再选择版本')
                if any(j['status'] in ('running','cancelling') and j['paper_id'] in revisions for j in self._paper_jobs.values()):raise ValueError('论文任务正在运行，请结束后再选择版本')
                removed=[];errors=[]
                if keep_id:
                    for ident,revision in revisions.items():
                        if ident==keep_id:continue
                        result=self.paper_delete(ident,revision)
                        if result['ok']:
                            removed.append(ident)
                            if result.get('warning'):errors.append(result['warning'])
                        else:errors.append(result['msg'])
                else:
                    choices=self.store.read('research_version_choices',[])
                    self.store.write('research_version_choices',(choices+[key])[-200:])
                return {'ok':True,'removed':removed,'errors':errors,'msg':'已保留所选版本；原始 PDF 和已生成成果保留' if keep_id else '已选择全部保留'}
        except (ValueError,OSError,TypeError) as exc:return {'ok':False,'msg':str(exc)}
