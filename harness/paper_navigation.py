"""Local reading anchors. Offsets are UTF-16 units in the concatenated text of a page."""
import logging
import re
import unicodedata
from itertools import groupby

from .research_graph import END, REF

HEADING = re.compile(
    r'^(?:(?P<number>\d{1,2}(?:\.\d{1,2}){0,4})[.)、]?\s+[A-Z\u4e00-\u9fff].*'
    r'|第[一二三四五六七八九十百零〇\d]+[章篇节].{1,75}'
    r'|(?i:abstract|introduction|background|related work|methods?|experiments?|results?|discussion|'
    r'conclusions?|limitations?|future work|acknowledg(?:e)?ments|appendi(?:x|ces)(?:\s+.{1,65})?'
    r'|摘要|引言|研究方法|实验结果|结论|致谢|附录.{0,40}))$')
ENTRY = re.compile(r'(?m)^[ \t]*\[[ \t]*([1-9]\d{0,3})[ \t]*\](?=[ \t]*\S|[ \t]*\n)')
MAX_HEADINGS = 2000


def _key(text):
    text = unicodedata.normalize('NFKC', text).casefold()
    return re.sub(r'\W+', '', re.sub(r'^\s*\d+(?:\.\d+)*[.)]?\s+', '', text))


def _bookmarks(path, pages):
    if not path:
        return []
    from pypdf import PdfReader
    items = []
    try:
        with path.open('rb') as stream:
            reader = PdfReader(stream)
            if reader.is_encrypted:
                reader.decrypt('')
            def walk(entries, depth):
                for entry in entries:
                    if len(items) >= MAX_HEADINGS:
                        break
                    if isinstance(entry, list):
                        if depth < 8:
                            walk(entry, depth+1)
                        continue
                    try:
                        index = reader.get_destination_page_number(entry)
                        label = ' '.join(entry.title.split())[:180]
                    except (ValueError, TypeError, KeyError, AttributeError):
                        continue
                    if label and isinstance(index, int) and 0 <= index < pages:
                        items.append({'title': label, 'page': index+1, 'level': depth})
            walk(reader.outline, 1)
    except Exception as exc:
        # Malformed optional PDF destinations must not block opening an imported paper.
        logging.warning('Ignoring unreadable PDF bookmarks: %s', type(exc).__name__)
        return []
    return items


def navigation(paper, path=None):
    bookmarks = _bookmarks(path, paper['pages'])
    by_page = {}
    for item in bookmarks:
        by_page.setdefault(item['page'], []).append(item)
    headings, refs, ambiguous, regions = [], {}, set(), {}
    inside = False
    for page, blocks in groupby(paper['blocks'], key=lambda b: b['page']):
        text = ''.join(b['text'] for b in blocks)
        # JS string indices count supplementary characters twice.
        def offset(pos):
            return len(text[:pos].encode('utf-16-le'))//2
        marker = REF.search(text)
        start = 0 if inside else marker.end() if marker else None
        end = END.search(text, start) if start is not None else None
        stop = end.start() if end else len(text)
        if start is not None:
            inside = end is None
            regions[page] = [offset(start), offset(stop)]
            for match in ENTRY.finditer(text, start, stop):
                number = match[1]
                if number in refs:
                    ambiguous.add(number)
                else:
                    refs[number] = {'page': page, 'offset': offset(match.start())}
        local = by_page.get(page, [])
        keys = {_key(item['title']): item for item in local}
        for line in re.finditer(r'[^\r\n]+', text):
            if start is not None and start <= line.start() < stop:
                continue
            title = ' '.join(line[0].split())
            if not title or len(title) > 180:
                continue
            anchor = keys.get(_key(title))
            if anchor is not None:
                # A figure label can repeat a section name before the real numbered heading.
                numbered = re.match(r'^\d+(?:\.\d+)*[.)]?\s+', anchor['title'])
                if numbered and not title.startswith(numbered[0].strip()+' '):
                    continue
                if 'offset' not in anchor or (not numbered and re.match(r'^\d+(?:\.\d+)*\s+', title)):
                    anchor['offset'] = offset(line.start())
                continue
            is_ref = REF.fullmatch(title)
            match = HEADING.fullmatch(title)
            if not is_ref and not match:
                continue
            if not is_ref and (title.endswith(('.', ',', '。', '，')) or '..' in title or len(title)>110
                               or re.match(r'(?i)^\d+[.)]?\s+(?:question|answer|example|问题|回答)\s*[:：]',title)):
                continue
            if bookmarks and not is_ref and not re.fullmatch(r'(?i)abstract|摘要',title):
                continue
            level = 1
            if match and match['number']:
                level += match['number'].count('.')
            if len(headings) < MAX_HEADINGS:
                headings.append({'page':page, 'title':title, 'level':level, 'offset':offset(line.start())})
    for number in ambiguous:
        refs.pop(number, None)
    for item in bookmarks:
        item.setdefault('offset', None)
    headings.extend(bookmarks)
    headings.sort(key=lambda h:(h['page'], h['offset'] or 0))
    return {'headings': headings[:MAX_HEADINGS], 'references':refs, 'regions':regions,
            'source':'PDF 书签' if bookmarks else '正文识别'}
