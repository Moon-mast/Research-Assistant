"""Align translation fragments without guessing which original text was omitted."""
import re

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
