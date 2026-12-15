"""Local hybrid retrieval, with the original paper/block identity kept outside the index.

BM25 over words, cosine over character n-grams and a corpus-fitted latent space,
reciprocal rank fusion, then query/passage interaction features. Nothing is sent to a
model here. The ephemeral index is bounded and never shared across stores.
"""
from collections import Counter, OrderedDict
import math
import re
import threading
import time
import zlib

from .research_budget import clip_utf8
from .research_checkpoint import digest
from .research_core import (_BODY, _TOPICS, _body_parts, _evidence_batches, _json_size, _passages,
                            normalized, tokens)
from .research_identity import with_paper_identity

VERSION = 5
STOP = set('a and an as at be by for from how in is of on or the this to was what were which with why '
           'compare 对比 比较 如何 什么 哪些 论文 文中 是否 作者 其中 结果是'.split())
ALIASES = {
    **_TOPICS, '数据集': 'dataset corpus benchmark', '准确率': 'accuracy', '精度': 'precision accuracy',
    '学习率': 'learning rate', '批量': 'batch size', '计算复杂度': 'complexity computation',
    '模型大小': 'parameters size', '错误率': 'error rate', '召回率': 'recall',
    '表格': 'table', '图示': 'figure', '公式': 'equation', '延迟': 'latency delay',
    '置信区间': 'confidence interval', '标准差': 'standard deviation', '预训练': 'pre-training pretraining',
    '硬件': 'hardware device', '计算设备': 'hardware device', '显卡': 'GPU graphics card',
}
WINDOW = 48
MAX_CACHE_CHARS = 2_200_000


def _words(text):
    values = []
    initialisms={w.casefold() for w in re.findall(r'\b[A-Z][A-Z0-9]{1,14}s\b',text)}
    for t in tokens(text):
        if t in STOP or len(t)>80:
            continue
        values.append(t)
        # Keep the original and a singular form. Research acronyms frequently
        # appear as GPUs, LLMs, CNNs, etc. in English source text.
        if t in initialisms or (len(t)>=4 and t.isalpha() and t.endswith('s') and
                                not t.endswith(('ss','us','is')) and t[:-1] not in STOP):
            values.append(t[:-1])
        if '-' in t or '_' in t:
            values.extend(part for part in re.split('[-_]',t) if len(part)>1 and part not in STOP)
    return values


def _expanded(question, terms):
    q = normalized(question).casefold()
    extra = []
    for zh, en in list(ALIASES.items()) + [(t['zh'],t['en']) for t in terms]:
        if zh.casefold() in q:
            extra.append(en)
        elif re.search(r'(?<![a-z0-9])' + re.escape(en.casefold()) + r'(?![a-z0-9])',q):
            extra.append(zh)
    return list(dict.fromkeys(extra))[:18]


def _grams(words):
    # A sparse vector over subwords keeps inflections and unseen compound terms searchable.
    features=Counter()
    for token,n in Counter(words).items():
        if len(token)<4:
            features[token]+=n
        else:
            for pos in range(len(token)-2):
                features[token[pos:pos+3]]+=n
    return features


def _unit(counter, df, count):
    weights={k:(1+math.log(v))*(1+math.log((count+1)/(df[k]+1))) for k,v in counter.items()}
    norm=math.sqrt(sum(v*v for v in weights.values())) or 1
    return {k:v/norm for k,v in weights.items()}


def _check(job, deadline):
    if job and job['cancel'].is_set():
        raise ValueError('检索已取消')
    if time.monotonic()>=deadline:
        raise ValueError('本地检索超时，请缩小论文数量或页码范围')


def _excerpt(text, query, expansion, width=300):
    """Return a contiguous source window centred on diverse query matches."""
    direct = set(_words(query))
    words = list(dict.fromkeys(_words(query) + _words(' '.join(expansion))))[:100]
    matches = []
    if words:
        pattern = '|'.join(re.escape(w) for w in sorted(words, key=len, reverse=True))
        matches = list(re.finditer(pattern, text, re.I))
    if not matches:
        return text[:width], 0
    # Count each term once. Repeated headers should not drown a rare hardware name.
    counts, first, best, focus = Counter(), 0, (0, 0, 0), 0
    for item in matches:
        counts[item[0].casefold()] += 1
        while item.end() - matches[first].start() > width or counts[matches[first][0].casefold()] > 1:
            old = matches[first][0].casefold()
            counts[old] -= 1
            if not counts[old]:
                del counts[old]
            first += 1
        span = item.end() - matches[first].start()
        score = (len(direct.intersection(counts)),len(counts),-span)
        if score > best:
            best = score
            focus = (item.end() + matches[first].start()) // 2
    start = max(0, min(len(text) - width, focus - width // 2))
    return text[start:start+width], focus - start


class LocalIndex:
    def __init__(self, paper, first, last, row_limit, job, deadline):
        self.rows=[]
        self.size=0
        self.freq=[]
        self.df=Counter()
        self.gdf=Counter()
        self.vectors=[]
        self.space=None
        title=clip_utf8(with_paper_identity(paper)['research_title'],120)
        for block,text in _body_parts(paper,first,last):
            _check(job,deadline)
            row=dict(paper_id=paper['id'],paper_title=title,id=block['id'],page=block['page'],text='')
            budget=min(1250,row_limit-_json_size(row))
            if budget<60:
                raise ValueError('证据超出输入预算，请缩短任务要求')
            for part in _passages(text,budget):
                if len(normalized(part))<5:
                    continue
                self.rows.append({**row,'text':part})
                words=_words(part)
                freq=Counter(words)
                self.freq.append(freq)
                self.df.update(freq.keys())
                vector=_grams(words)
                self.gdf.update(vector.keys())
                self.vectors.append(vector)
                self.size+=len(part)
        n=len(self.rows)
        self.lengths=[sum(f.values()) for f in self.freq]
        self.average=sum(self.lengths)/max(1,n) or 1
        for i,vec in enumerate(self.vectors):
            if i%50==0:
                _check(job,deadline)
            self.vectors[i]=_unit(vec,self.gdf,n)
        if 6<=n<=4500:
            self._fit_space(job,deadline)

    def _fit_space(self,job,deadline):
        """Deterministic randomized truncated SVD of this paper's TF-IDF matrix."""
        try:
            import numpy as np
        except (ImportError,OSError):
            return  # Sparse cosine remains available on legacy installs.
        width=512
        n=len(self.rows)
        matrix=np.zeros((n,width),dtype=np.float32)
        for i,f in enumerate(self.freq):
            if i%50==0:
                _check(job,deadline)
            for term,weight in _unit(f,self.df,n).items():
                matrix[i,zlib.crc32(term.encode())%width]+=weight
        if not matrix.any():
            return
        rank=min(40,max(3,n//3))
        rng=np.random.default_rng(731)
        sketch=matrix@rng.standard_normal((width,min(n,rank+8)),dtype=np.float32)
        try:
            q,_=np.linalg.qr(sketch,mode='reduced')
            _check(job,deadline)
            _,s,vt=np.linalg.svd(q.T@matrix,full_matrices=False)
            basis=vt[:min(rank,int((s>1e-5).sum()))].T.copy()
        except np.linalg.LinAlgError:
            return
        if basis.shape[1]:
            vectors=matrix@basis
            vectors/=np.maximum(np.linalg.norm(vectors,axis=1,keepdims=True),1e-6)
            self.space=basis,vectors

    def _latent(self,query):
        import numpy as np
        basis,vectors=self.space
        vec=np.zeros(basis.shape[0],dtype=np.float32)
        for term,w in _unit(Counter(t for t in query if t in self.df),self.df,len(self.rows)).items():
            vec[zlib.crc32(term.encode())%len(vec)]+=w
        projected=vec@basis
        return vectors@(projected/max(float(np.linalg.norm(projected)),1e-6))

    def rank(self, question, expansion, k, job, deadline):
        if not self.rows:
            return []
        direct=_words(question)
        query=list(dict.fromkeys(direct+_words(' '.join(expansion))))[:100]
        terms=set(query)
        primary=set(direct)
        n=len(self.rows)
        idf={t:math.log(1+(n-self.df[t]+.5)/(self.df[t]+.5))*(1 if t in primary else .55)
             for t in query if self.df[t]}
        literal=[t for t in query if t in primary and t in self.df]
        vector=_unit(_grams(query+literal*2),self.gdf,n)
        lsa=self._latent(query) if self.space else None
        bm25,cosines=[],[]
        for i,(freq,vec) in enumerate(zip(self.freq,self.vectors)):
            if i%60==0:
                _check(job,deadline)
            length=.25+.75*self.lengths[i]/self.average
            bm25.append(sum(idf[t]*freq[t]*2.2/(freq[t]+1.2*length) for t in query if t in freq))
            similarity=sum(val*vec.get(t,0.) for t,val in vector.items())
            if lsa is not None:
                similarity=.64*similarity+.36*max(0.,float(lsa[i]))
            cosines.append(similarity)
        fused=Counter()
        for scores in (bm25,cosines):
            for rank,i in enumerate(sorted(range(n),key=lambda i:-scores[i])[:WINDOW],1):
                if scores[i]>1e-6:
                    fused[i]+=1/(30+rank)
        for i in range(min(n,max(4,k))):
            fused.setdefault(i,0)
        ranked=[]
        for i,rrf in fused.items():
            row=self.rows[i]
            interaction=rerank(question,row,terms,idf,bm25[i],cosines[i],rrf)
            if literal:
                # Query expansion must not outweigh every literal query term.
                direct_hits=sum(t in self.freq[i] for t in literal)
                interaction=.73*interaction+.27*direct_hits/len(literal)
            ranked.append((interaction,i))
        ranked.sort(key=lambda pair:(-pair[0],pair[1]))
        # Avoid spending the whole budget on a single repeated paragraph or figure.
        selected,blocks,seen=[],set(),set()
        for relevant in (True,False):
            # Keep strong adjacent passages (a formula often follows its explanation
            # in the very same block). Prefer diversity only among close scores.
            remaining=ranked.copy()
            while remaining:
                score,i=max(remaining,key=lambda item:item[0]-(.065 if self.rows[item[1]]['id'] in blocks else 0))
                remaining.remove((score,i))
                row=self.rows[i]
                matches=bm25[i]>0 or cosines[i]>=.24
                if matches!=relevant:
                    continue
                key=normalized(row['text'])
                if key in seen:
                    continue
                seen.add(key)
                blocks.add(row['id'])
                detail={'bm25':round(bm25[i],4),'vector':round(cosines[i],4),
                        'rrf':round(fused[i],6),'rerank':round(score,4),'matched':matches}
                selected.append((row,detail))
                if len(selected)>=k:
                    return selected
        return selected


def rerank(question,row,terms,idf,bm25,cosine,rrf):
    """Local interaction reranker: rare term coverage, phrase/proximity and numeric context."""
    text=normalized(row['text']).casefold()
    words=_words(row['text'])
    hits=set(words)&terms
    coverage=sum(idf[t] for t in hits)/(sum(idf.values()) or 1)
    positions=[(i,t) for i,t in enumerate(words) if t in hits]
    closest=max((1/(1+(j-i-1)/5) for (i,x),(j,y) in zip(positions,positions[1:]) if x!=y),default=0)
    phrase=normalized(question).casefold() in text
    numeric=set(re.findall(r'(?<!\w)\d+(?:\.\d+)?',question))
    numbers=len(numeric.intersection(words))/max(1,len(numeric))
    section=bool(_BODY.search(text[:130]))
    score=(.29*rrf*15.5 + .13*bm25/(1+bm25) + .16*cosine + .22*coverage +
           .08*closest + .12*phrase + .08*numbers + .025*section)
    return score*(.81 if row['page']==1 else 1)


class RetrievalCache:
    def __init__(self):
        self.lock=threading.Lock()
        self.build=threading.Semaphore(1)
        self.entries=OrderedDict()
        self.epoch=0

    def clear(self):
        with self.lock:
            self.entries.clear()
            self.epoch+=1

    def index(self,paper,first,last,limit,job,deadline):
        key=(VERSION,paper['id'],paper.get('revision'),digest(paper['blocks']),first,last,limit)
        while not self.build.acquire(timeout=.1):
            _check(job,deadline)
        try:
            _check(job,deadline)
            with self.lock:
                epoch=self.epoch
                if key in self.entries:
                    self.entries.move_to_end(key)
                    return self.entries[key],True
            index=LocalIndex(paper,first,last,limit,job,deadline)
            _check(job,deadline)
            with self.lock:
                if epoch==self.epoch:
                    self.entries[key]=index
                    while len(self.entries)>5 or sum(item.size for item in self.entries.values())>MAX_CACHE_CHARS:
                        self.entries.popitem(last=False)
            return index,False
        finally:
            self.build.release()


def hybrid_evidence(papers,question,first,last,*,limit,compare,cache,terms=(),job=None,per_paper=4,timeout=60,compact=False):
    deadline=time.monotonic()+timeout
    row_limit=(limit-4)//2 if compare else limit-2
    expansion=_expanded(question,terms)
    groups,selected,sources,weak=[],[],{},[]
    total=hits=latent=0
    for pos,paper in enumerate(papers,1):
        _check(job,deadline)
        if job:
            job['progress']=f'本地混合检索与重排 · {pos}/{len(papers)}'
        index,hit=cache.index(paper,first,last,row_limit,job,deadline)
        hits+=hit
        latent+=bool(index.space)
        total+=sum(first<=b['page'] and (not last or b['page']<=last) for b in paper['blocks'])
        ranked=index.rank(question,expansion,per_paper,job,deadline)
        lookup={b['id']:b for b in paper['blocks']}
        if not any(d['matched'] for _,d in ranked):
            weak.append(paper['title'][:48])
        group=[]
        for row,detail in ranked:
            block=lookup[row['id']]
            sources[paper['id'],block['id']]={'paper_id':paper['id'],'paper_title':paper['title'],**block}
            quote,focus=_excerpt(row['text'],question,expansion)
            group.append({**row,'text':quote} if compact else row)
            selected.append({**detail,'title':row['paper_title'],'paper_id':paper['id'],'block_id':row['id'],
                             'quote':quote,'focus':focus,'page':row['page']})
        if group:
            groups.append(group)
    if not groups or (compare and len(groups)<2):
        raise ValueError('证据不足，所选范围需要'+('至少两篇' if compare else '')+'可核对的正文')
    batches=_evidence_batches(groups,limit,compare)
    method='BM25 关键词召回 + 子词向量'+('与本地 LSA' if latent else '')+'，RRF 融合后按词距、覆盖和数值重排'
    scope=method+f'，选中 {len(selected)} 段，不代表全文覆盖。'
    if compact:
        scope+='本机小模型按片段编号引用，每条引句由程序从当前检索窗口逐字取回。'
    if weak:
        scope+='证据不足，以下论文未找到可靠匹配，仅作背景：'+'、'.join(weak)
    if compare:
        scope+='各批至少含两篇，不代表完成全部逐对比较。'
    return list(sources.values()),batches,total,scope,{'method':method,'hits':selected,'index_hits':hits,'latent_indexes':latent}
