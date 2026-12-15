"""Align translation fragments without guessing which original text was omitted."""
import re

# The same protection and alignment contract applies to reports and reading selections.
PROTECTED = re.compile(r'```[\s\S]*?```|`[^`\n]+`|\$\$[\s\S]*?\$\$|\$[^$\n]+\$|\\\[[\s\S]*?\\\]|\\\([\s\S]*?\\\)|PRESERVE_\d{4}')


def _pattern(pairs, reverse):
    pattern = PROTECTED
    if pairs:
        keys = '|'.join(map(re.escape, sorted(pairs, key=len, reverse=True)))
        if not reverse:
            keys = r'(?<![a-z0-9_])(?:' + keys + r')(?![a-z0-9_])'
        pattern = re.compile(PROTECTED.pattern + r'|(?P<term>(?i:' + keys + '))')

    return pattern


def protect_translation(rows, terms=(), language='中文'):
    protected = {}
    reverse = language in ('English', '英文', '英语')
    pairs = {t['zh' if reverse else 'en'].casefold(): t['en' if reverse else 'zh'] for t in terms}
    pattern = _pattern(pairs, reverse)

    def protect(match):
        if len(protected) >= 9999:
            raise ValueError('受保护的公式和代码过多，请缩小范围')
        key = f'PRESERVE_{len(protected)+1:04d}'
        protected[key] = pairs[match[0].casefold()] if match.lastgroup == 'term' else match[0]
        return key

    for position, row in enumerate(rows, 1):
        row['translation_id'] = 'T' + str(position)
        row['text'] = pattern.sub(protect, row['text'])
    return protected


def restore_translation(text, protected):
    # One pass, so literal markers inside code do not trigger a second replacement.
    return re.sub(r'PRESERVE_\d{4}', lambda m: protected[m[0]], text)


def glossary(store):
    from .research_checkpoint import digest
    terms = store.read('reader-glossary', None)
    if terms is None and not (store.root/'reader-glossary.json').exists():
        terms=[]
    if not isinstance(terms, list) or len(terms) > 500 or any(
            not isinstance(t, dict) or set(t) != {'en', 'zh'} or
            not all(isinstance(v, str) and 1 <= len(v) <= 100 and v.isprintable() for v in t.values())
            for t in terms):
        raise ValueError('术语库格式无效，请检查本地术语文件')
    return terms, digest(terms)


def reading_segments(text, *, paragraph_breaks=True, pattern=PROTECTED):
    """Return lossless paragraphs. Never cut a delimited formula or a citation at a line break."""
    protected = [(m.start(),m.end()) for m in pattern.finditer(text)]
    protected += [(m.start(),m.end()) for m in re.finditer(r'\[\s*\d{1,4}(?:\s*[,，;；]\s*\d{1,4})*\s*\]', text)]
    protected.sort()
    index = start = size = 0
    soft = 0
    for i, char in enumerate(text,1):
        size += len(char.encode())
        while index < len(protected) and protected[index][1] <= i:
            index += 1
        if index < len(protected) and protected[index][0] < i < protected[index][1]:
            continue
        if char in ' \n。；':
            soft = i
        if paragraph_breaks and char == '\n':
            line = text[start:i].rstrip()
            if not line or (len(line) >= 65 and not line.endswith(('.', '。', '!', '?', '：', ':', '？', '！'))
                            and not text.startswith('\n', i) and size < 850):
                continue
            stop = i
        elif size >= 1000:
            stop = soft if start+30 < soft <= i else i
        else:
            continue
        yield text[start:stop]
        start = stop
        size = len(text[start:i].encode())
    if start < len(text):
        yield text[start:]


def translation_splitter(terms, language, *, report=False):
    """Use the same term boundaries for planning, splitting and actual translation."""
    reverse = language in ('English', '英文', '英语')
    pattern = _pattern({t['zh' if reverse else 'en'].casefold() for t in terms}, reverse)

    def split(text):
        pending = ''
        for part in reading_segments(text, paragraph_breaks=not report, pattern=pattern):
            if not report:
                yield part
                continue
            if len(part) > 1200:
                raise ValueError('完整公式或代码超出单条引文 1200 字上限，请使用阅读器选段翻译')
            if pending and len(part.strip()) < 5 and len(pending)+len(part) <= 1200:
                pending += part
                continue
            if pending:
                yield pending
            pending = part
        if pending:
            yield pending
    return split


def align_translation(payload,rows):
    paragraphs=[p for section in payload.get('sections',[]) for p in section.get('paragraphs',[])]
    if not paragraphs or any(not isinstance(p.get('text'),str) or not p['text'].strip() for p in paragraphs):return None
    ids=[r['translation_id'] for r in rows]
    marked=any('translation_id' in p for p in paragraphs)
    if marked:
        grouped={ident:[] for ident in ids}
        for p in paragraphs:
            ident=p.get('translation_id')
            if not isinstance(ident,str) or ident not in grouped:return None
            grouped[ident].append(p['text'])
        if any(not values for values in grouped.values()):return None
        texts=['\n\n'.join(grouped[ident]) for ident in ids]
    elif len(rows)==1:
        texts=['\n\n'.join(p['text'] for p in paragraphs)]
    elif len(paragraphs)==len(rows):texts=[p['text'] for p in paragraphs]
    else:return None
    for text,row in zip(texts,rows):
        expected=re.findall(r'PRESERVE_\d{4}',row['text'])
        if any(text.count(key)!=row['text'].count(key) for key in expected):return None
        if set(re.findall(r'PRESERVE_\d{4}',text))-set(expected):return None
    return [{'text':text,'origin':'fact'} for text in texts]


def translate_report_batch(owner, job, prompt, rows, index, total):
    """Resume per-row repairs without replaying an already failed bulk alignment."""
    import json
    from . import research_checkpoint as checkpoint
    if checkpoint.load_part(job, 'translation-recovery', prompt) is not True:
        payload = owner._research_call(prompt, job)
        paragraphs = align_translation(payload, rows)
        if paragraphs is not None:
            return payload, paragraphs
        if job['cancel'].is_set():
            raise ValueError('任务已取消')
        # Keep neither the unaligned text nor its suggested glossary.
        checkpoint.save_part(job, 'translation-recovery', prompt, True)
    paragraphs = []
    prefix = prompt.rsplit('\n资料：', 1)[0]
    for position, row in enumerate(rows, 1):
        if job['cancel'].is_set():
            raise ValueError('任务已取消')
        job['progress'] = f'翻译分块 {index}/{total} · 自动逐段恢复 {position}/{len(rows)}'
        single = (prefix + '\n本次仅翻译这一条原文，完整翻译，不要总结。允许拆分译文段落，translation_id 保持不变。\n资料：'
                  + json.dumps([row], ensure_ascii=False))
        aligned = checkpoint.load_part(job, 'translation-single', single)
        if aligned is not None:
            # A repaired row is stored after grouping, so exactly one paragraph
            # must still match this source before the caller binds evidence by index.
            if isinstance(aligned, list) and len(aligned) == 1 and isinstance(aligned[0], dict):
                aligned = align_translation({'sections': [{'paragraphs': aligned}]}, [row])
            else:
                aligned = None
            if aligned is None:
                job['cache_hits'] -= 1
        if aligned is None:
            aligned = align_translation(owner._research_call(single, job), [row])
            if aligned is None:
                raise ValueError(f'第 {row["page"]} 页原文片段 {row["id"]} 逐段恢复后仍为空或遗漏公式/代码；未将其当作完整译文')
            if job['cancel'].is_set():
                raise ValueError('任务已取消')
            checkpoint.save_part(job, 'translation-single', single, aligned)
        paragraphs.extend(aligned)
    return {'title':'译文'}, paragraphs
