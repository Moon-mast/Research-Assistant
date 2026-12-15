"""Read-only paper identity hints from stored PDF text, never from cited works."""
import re
import unicodedata

REF = re.compile(r'(?im)^\s*(?:\d+(?:\.\d+)*[.)]?\s+)?(?:references|bibliography|参考文献)\s*[:：]?\s*$')
ARXIV = r'\d{2}(?:0[1-9]|1[012])\.\d{4,5}'
_FILE = re.compile(rf'(?:arxiv[ _:-]*)?({ARXIV})(?:v([1-9]\d{{0,3}}))?(?:\.pdf)?', re.I)
# The rotated arXiv margin is normally extracted at the *end* of page one.
# A bare arXiv:... (even with a version) could just be a cited preprint.
STAMP = re.compile(
    rf'(?im)^[ \t]*arxiv[ \t]*:[ \t]*({ARXIV})v([1-9]\d{{0,3}})'
    r'[ \t]*\[[a-z][a-z.\-]+\][ \t]+\d{1,2}[ \t]+'
    r'(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[ \t]+(?:19|20)\d{2}[ \t\r]*$')
_HEADER = re.compile(r'^(?:published (?:as|in) |under review |proceedings of |.+©\s*\d{4}|\d{4}-\d\d-\d\d$|\d{1,5}$)', re.I)
_SECTION = re.compile(r'^(?:\d+[.)]?\s*)?(?:abstract|introduction|references|bibliography|related work|conclusions?|contents|keywords|摘要|目录|参考文献|引言)\b', re.I)
_CONTINUE = re.compile(r'^(?:and|for|from|with|via|towards?|of|in|on|by|using|through|to|across|at|under|a|an|the)\b', re.I)


def _clean(value):
    return ' '.join(unicodedata.normalize('NFKC', str(value or '')).split())


def _title_like(text):
    return (8 <= len(text) <= 240 and not _SECTION.match(text)
            and not re.search(r'(?i)@|https?://|arxiv\s*:|\.pdf$|^untitled\b|^microsoft (?:word|powerpoint)\b|^\w+\.(?:docx?|tex)$', text)
            and sum(c.isalpha() for c in text) >= 7)


def _front_title(front, stamped):
    lines = [_clean(line) for line in front[:4500].splitlines() if line.strip()]
    while lines and _HEADER.match(lines[0]):
        lines.pop(0)
    if not lines or not (stamped or any(re.match(r'(?i)^(?:abstract\b|摘要)', s) for s in lines[1:])):
        return ''
    title = lines[0]
    if re.search(r'(?i)^(?:we |this (?:paper|work) |in this |university |department |preprint\b)|[.;。]$', title):
        return ''
    for i, line in enumerate(lines[1:3], 1):
        if _SECTION.match(line) or re.search(r'[@,*†‡∗⋄]|https?://|\b(?:university|institute|laboratory)\b|^[A-Z]\.', line, re.I):
            break
        # Do not append author lists just because names are also title-cased.
        if not (title.endswith((':', '-', '–')) or _CONTINUE.match(line)
                or re.search(r'(?i)\b(?:of|and|the|for|to|via|with|in|on)$', title)
                or (title.isupper() and line.isupper())
                or (i == 1 and len(title) >= 40 and len(line.split()) <= 4 and len(lines) > 2
                    and re.search(r'[,†∗*]', lines[2]) and not re.search(r'[,†∗*]', title))):
            break
        title += ' ' + line
    return title if _title_like(title) else ''


def with_paper_identity(record, *, filename=None):
    """Return a shallow copy. Keep original title, metadata and explicit identity.

    On import filename is the source stem; older records used that stem as title.
    A known version is never replaced or transferred between different IDs.
    """
    result = dict(record)
    page = ''.join(b['text'] for b in record.get('blocks', ()) if b['page'] == 1)
    front = REF.split(page, maxsplit=1)[0]
    stamps = set(STAMP.findall(front))
    stamp = next(iter(stamps)) if len(stamps) == 1 else None
    name = _FILE.fullmatch(_clean(filename if filename is not None else record.get('title')))
    ident = record.get('arxiv_id')
    if not ident and (stamp or name):
        ident = stamp[0] if stamp else name[1]
        result['arxiv_id'] = ident
    if ident and not record.get('version'):
        if stamp and stamp[0] == ident:
            result['version'] = int(stamp[1])
        elif name and name[1] == ident and (filename is not None or not record.get('arxiv_id')):
            result['version'] = int(name[2] or 0)
    metadata = _clean((record.get('metadata') or {}).get('title'))
    title = metadata if _title_like(metadata) else _front_title(STAMP.sub('', front), bool(stamp))
    result['research_title'] = title or record.get('title', '')
    return result
