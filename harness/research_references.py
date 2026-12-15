"""Local bibliography previews, consent-bound public metadata and arXiv imports."""
import json
import re
import time
import uuid
import xml.etree.ElementTree as ET
from tempfile import TemporaryDirectory
from pathlib import Path
from urllib.parse import quote, urlencode
from urllib.request import build_opener, HTTPRedirectHandler, Request

from .research_discovery import ARXIV_ID, ArxivRedirect
from .research_graph import references
from .research_identity import ARXIV, STAMP
from .research_network import download_pdf, fetch_metadata

_ARX = re.compile(rf'(?i)\b(?:arxiv\s*:\s*|arxiv\.org/(?:abs|pdf)/|10\.48550/arxiv\.)'
                  rf'((?:{ARXIV}|[a-z-]{{2,20}}(?:\.[a-z]{{2}})?/\d{{7}})(?:v[1-9]\d{{0,3}})?)(?!\w|\.\d)')
_DOI = re.compile(r'(?i)\b10\.\d{4,9}/[-._;()/:a-z0-9]{1,140}(?![\w/])')
_NUMBER = re.compile(r'^\s*(?:\[\s*\d{1,4}\s*\]|\d{1,3}[.)]\s+)')
_YEAR = re.compile(r'\b(?:19|20)\d\d\b')
_PRIVATE = re.compile(r'(?i)unpublished|private|personal communication|confidential|in preparation|未公开|未发表|内部|保密|私人')


def _entries(paper):
    # Only the bounded references region, never a fallback scan over the body.
    blocks = references(paper)
    numbered = any(_NUMBER.match(line) for b in blocks for line in b['text'].splitlines())
    text = ''
    for block in blocks:
        for line in STAMP.sub('', block['text']).splitlines():
            line = line.strip()
            if not line or line.isdigit():
                continue
            start = _NUMBER.match(line) if numbered else (_YEAR.search(line) or _ARX.search(line) or _DOI.search(line))
            if text and start:
                yield page, text
                text = ''
            if not text:
                page = block['page']
            if len(text) <= 1500:
                text = (text + ' ' + line[:1501]).strip()
    if text:
        yield page, text


def _key(text):
    return ''.join(c for c in text.casefold() if c.isalnum())


def _fields(text):
    """Accept structured author. [year.] title. venue/year, not arbitrary snippets."""
    clean = _NUMBER.sub('', text).strip()
    years = set(_YEAR.findall(_DOI.sub('', _ARX.sub('', clean))))
    if len(years) != 1:
        return {}
    year = years.pop()
    match = re.match(r'(.{2,180}?)(?:\s+\(?' + year + r'\)?[.,:]|\.)\s+'
                     r'[“"]?([^.;!?。\[\]"”]{10,180})[”"]?(?:[.,。]|\[[JC]\])', clean)
    if not match:
        return {}
    authors, title = match[1], match[2].strip()
    if not re.fullmatch(r"[\w ,.’'&-]+", authors) or not re.fullmatch(r"[\w ,:’'&()+–-]+", title):
        return {}
    names = re.findall(r"[^\W\d_]{2,}", re.split(r',|\band\b|\bet al\b|&', authors)[0])
    if not names or len(names) > 4 or len(_key(title)) < 10 or _YEAR.search(title):
        return {}
    if not (all(s[0].isupper() for s in names) or re.fullmatch(r'[\u4e00-\u9fff]{2,4}', names[0])):
        return {}
    return {'title': title, 'author': names[-1], 'year': year}


def _preview(text):
    if len(text) > 1500 or _PRIVATE.search(text):
        return {'reason': '条目过长或有非公开标记，不外发'}
    arx = set(_ARX.findall(text))
    dois = {s.rstrip('.,;').lower() for s in _DOI.findall(text)}
    if len(arx) > 1 or len(dois) > 1:
        return {'reason': '多个标识，无法确定条目边界'}
    ident, doi = next(iter(arx), ''), next(iter(dois), '')
    fields = _fields(text)
    if ident and not ARXIV_ID.fullmatch(ident):
        return {'reason': 'arXiv 标识无效'}
    if not (ident or doi or fields):
        return {'reason': '缺少明确标识或可拆分的题名、作者与年份'}
    return {'arxiv': ident, 'doi': doi, **fields}


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError('拒绝 Crossref 跳转')


def _crossref(row, cancel):
    doi = row['doi']
    suffix = '/' + quote(doi, safe='/') if doi else '?' + urlencode({
        'query.title': row['title'], 'rows': 5, 'select': 'DOI,title,author,issued'})
    request = Request('https://api.crossref.org/works' + suffix,
                      headers={'User-Agent': 'Research-Assistant/0.15', 'Accept': 'application/json'})
    if cancel.is_set():
        raise InterruptedError()
    end = time.monotonic() + 20
    with build_opener(_NoRedirect()).open(request, timeout=10) as response:
        raw = bytearray()
        while True:
            if cancel.is_set() or time.monotonic() > end:
                raise InterruptedError()
            piece = response.read1(65536)
            if not piece:
                break
            raw.extend(piece)
            if len(raw) > 2_000_000:
                raise ValueError('Crossref 响应过大')
    data = json.loads(raw)['message']
    result = []
    for item in [data] if doi else data['items']:
        actual = item['DOI'].lower()
        title = (item.get('title') or [''])[0].strip()
        if not title or not _DOI.fullmatch(actual) or (doi and actual != doi):
            continue
        result.append({'title': title[:500], 'doi': actual,
                       'author': (item.get('author') or [{}])[0].get('family', ''),
                       'year': str(item.get('issued', {}).get('date-parts', [['']])[0][0])})
    return result


def _arxiv(row, cancel):
    params = {'id_list': row['arxiv']} if row['arxiv'] else {'search_query': 'ti:"' + row['title'] + '"', 'max_results': 5}
    raw = fetch_metadata('https://export.arxiv.org/api/query?' + urlencode(params), build_opener(ArxivRedirect()), cancel=cancel)
    ns = '{http://www.w3.org/2005/Atom}'
    result = []
    for entry in ET.fromstring(raw).findall(ns + 'entry'):
        ident = entry.findtext(ns + 'id', '').split('/abs/')[-1]
        title = ' '.join(entry.findtext(ns + 'title', '').split())
        if not ARXIV_ID.fullmatch(ident) or not title:
            continue
        authors = [a.findtext(ns + 'name', '') for a in entry.findall(ns + 'author')]
        result.append({'arxiv': ident, 'title': title[:500], 'authors': authors[:30],
                       'author': (authors or [''])[0].split(' ')[-1], 'year': entry.findtext(ns + 'published', '')[:4]})
    return result


def _base(ident):
    return re.sub(r'v\d+$', '', ident)


def _match(row, candidates, kind):
    if row[kind]:
        matches = [c for c in candidates if c[kind] == row[kind] or
                   (kind == 'arxiv' and _base(c[kind]) == row[kind])]
        if row.get('title'):
            matches = [c for c in matches if _key(c['title']) == _key(row['title'])]
    else:
        matches = [c for c in candidates if _key(c['title']) == _key(row['title'])
                   and _key(c['author']) == _key(row['author']) and c['year'] == row['year']]
    return matches[0] if len(matches) == 1 else None


def _lookup(owner, row, cancel):
    notes, found = [], {}
    ambiguous = conflict = False
    for kind, label in [('doi', 'Crossref'), ('arxiv', 'arXiv')]:
        if not row[kind] and (row['arxiv'] or row['doi']):
            continue
        if kind == 'doi' and row['doi'].startswith('10.48550/arxiv.'):
            notes.append('arXiv DOI 非 Crossref 注册，未核验 DOI')
            continue
        if cancel.is_set():
            break
        try:
            if kind == 'doi':
                candidates = _crossref(row, cancel)
            else:
                with owner._research_search_lock:
                    if cancel.wait(max(0, 3 - (time.monotonic() - owner._research_last_search))):
                        break
                    try:
                        candidates = _arxiv(row, cancel)
                    finally:
                        owner._research_last_search = time.monotonic()
            match = _match(row, candidates, kind)
            if match:
                found[kind] = match
                notes.append(label + (' 标识核验通过' if row[kind] else ' 题名、首作者与年份一致'))
            elif candidates and (row[kind] or any(_key(c['title']) == _key(row['title']) for c in candidates)):
                ambiguous = True
                notes.append(label + ' 候选不唯一或书目信息不符')
            else:
                notes.append(label + ' 未命中')
        except Exception as exc:
            notes.append(label + ' 核验失败：' + type(exc).__name__)
    if len(found) == 2 and _key(found['doi']['title']) != _key(found['arxiv']['title']):
        conflict = True
        notes.append('两个来源题名不一致')
    # An unrelated same-title Crossref edition must not veto a unique arXiv
    # title + primary author + year hit. Never transfer a disputed DOI to it.
    conflict |= ambiguous and (not found or bool(row['arxiv'] or row['doi']))
    return {'key': row['key'], 'status': 'ambiguous' if conflict else 'hit' if found else 'failed',
            'note': '；'.join(notes), **found}


def _library(owner):
    library = {}
    for item in owner.papers_list()['items']:
        try:
            paper = owner._paper_record(item['id'])
        except (ValueError, OSError):
            continue
        if paper.get('arxiv_id'):
            library[_base(paper['arxiv_id'])] = item['id']
    return library


def _choose(items, keys):
    if not isinstance(keys, list) or not 1 <= len(keys) <= 10 or any(not isinstance(k, str) or k not in items for k in keys):
        raise ValueError('请从本次结果中选择 1–10 条有效记录')
    return [items[k] for k in dict.fromkeys(keys)]


class ResearchReferencesMixin:
    def research_references(self, ids):
        if not isinstance(ids, list) or not 1 <= len(ids) <= 30 or not all(isinstance(i, str) for i in ids):
            return {'ok': False, 'msg': '请选择 1–30 篇来源论文'}
        rows, queries = [], {}
        try:
            for ident in dict.fromkeys(ids):
                paper = self._paper_record(ident)
                for page, text in _entries(paper):
                    key = uuid.uuid4().hex
                    row = dict(key=key, source=ident, page=page, **_preview(text))
                    if not row.get('reason'):
                        queries[key] = row
                    rows.append(dict(row, quote=text[:350], source_title=paper['title'][:150]))
                    if len(rows) >= 200:
                        break
                if len(rows) >= 200:
                    break
            with self._lock:
                self._reference_queries = queries
            return {'ok': True, 'items': rows, 'limited': len(rows) >= 200}
        except (ValueError, OSError) as exc:
            return {'ok': False, 'msg': str(exc)}

    def research_reference_lookup(self, keys, confirmed=False):
        if confirmed is not True:
            return {'ok': False, 'msg': '请先确认仅检索公开书目'}
        try:
            rows = _choose(getattr(self, '_reference_queries', {}), keys)
        except ValueError as exc:
            return {'ok': False, 'msg': str(exc)}

        def run(job):
            items, seen = [], {}
            library = _library(self)
            for index, row in enumerate(rows, 1):
                if job['cancel'].is_set():
                    break
                job['progress'] = f'核验公开书目 {index}/{len(rows)}'
                query = tuple(row.get(k) for k in ('arxiv', 'doi', 'title', 'author', 'year'))
                if query not in seen:
                    seen[query] = _lookup(self, row, job['cancel'])
                if job['cancel'].is_set():
                    break
                result = dict(seen[query], key=row['key'])
                result['existing'] = library.get(_base(result.get('arxiv', {}).get('arxiv', '')), '')
                items.append(result)
            return {'items': items}
        return self._research_start('reference_lookup', run, list({r['source'] for r in rows}))

    def research_reference_download(self, job_id, keys, confirmed=False):
        if confirmed is not True or not isinstance(job_id, str):
            return {'ok': False, 'msg': '请先确认下载公开 PDF'}
        with self._lock:
            job = self._research_jobs.get(job_id, {})
            if job.get('action') != 'reference_lookup' or job.get('status') != 'completed':
                return {'ok': False, 'msg': '请先完成参考文献核验'}
            try:
                rows = _choose({r['key']: r['arxiv'] for r in job['result']['items']
                                if r['status'] == 'hit' and r.get('arxiv')}, keys)
            except ValueError as exc:
                return {'ok': False, 'msg': str(exc)}
            if any(j['action'] == 'reference_download' and j['status'] in ('running', 'cancelling')
                   for j in self._research_jobs.values()):
                return {'ok': False, 'msg': '正在下载参考文献，请稍后再试'}
            return self._research_start('reference_download', lambda j: self._download_references(j, rows))

    def _download_references(self, job, rows):
        cancel = job['cancel']
        imported, errors, skipped = [], [], []
        library = _library(self)
        for index, row in enumerate(rows, 1):
            if cancel.is_set():
                break
            ident = row['arxiv']
            base = _base(ident)
            if base in library:
                skipped.append(ident)
                continue
            prefix = f'参考文献 PDF {index}/{len(rows)} · '
            job['progress'] = prefix + ident
            try:
                with TemporaryDirectory() as tmp:
                    path = Path(tmp) / 'paper.pdf'
                    with self._research_search_lock:
                        if cancel.wait(max(0, 3 - (time.monotonic() - self._research_last_search))):
                            break
                        try:
                            if not download_pdf(ident, path, build_opener(ArxivRedirect()), cancel,
                                                progress=lambda s: job.update(progress=prefix + s)):
                                break
                        finally:
                            self._research_last_search = time.monotonic()
                    if cancel.is_set():
                        break
                    result = self.paper_import(str(path), research=True, cancel=cancel)
                    if not result['ok']:
                        raise ValueError(result['msg'])
                    with self._lock:
                        paper = self._paper_record(result['id'])
                        if not result.get('existing'):
                            paper.update(title=row['title'], arxiv_id=base, version=int(ident[len(base)+1:] or 0),
                                         source_url='https://arxiv.org/abs/' + ident, published=row['year'],
                                         metadata={'title': row['title'], 'authors': ', '.join(row['authors'])})
                            self._paper_save(paper)
                        library[base] = paper['id']
                        imported.append(dict(result, title=paper['title'], arxiv=ident))
            except Exception as exc:
                errors.append({'id': ident, 'error': str(exc)})
        return {'imported': imported, 'errors': errors, 'skipped': skipped,
                'note': '已跳过库内或重复项：' + '、'.join(skipped) if skipped else ''}
