"""Evidence-backed local citation networks; centrality is not field authority."""
import collections
import re

REF=re.compile(r'(?im)^\s*(?:\d+(?:\.\d+)*[.)]?\s+)?(?:references|bibliography|参考文献)\s*[:：]?\s*$')
END=re.compile(r'(?im)^\s*(?:appendix|appendices|acknowledg(?:e)?ments|附录)\b')


def year_of(paper):
    value=str(paper.get('published',''))
    found=re.search(r'\b(19\d{2}|20\d{2})\b',value)
    if found:return int(found[1])
    ident=paper.get('arxiv_id','')
    if re.match(r'^\d{4}\.\d+',ident):
        year=int(ident[:2]);return 2000+year if year<91 else 1900+year
    return None


def canonical(text):
    chars=[];positions=[]
    for i,c in enumerate(text):
        if c.isalnum():
            for lower in c.casefold():chars.append(lower);positions.append(i)
    return ''.join(chars),positions


def references(paper):
    active=False;result=[]
    for block in paper['blocks']:
        text=block['text'];heading=REF.search(text)
        if heading:active=True;start=heading.end()
        elif not active:continue
        else:start=0
        ending=END.search(text,start)
        part=text[start:ending.start() if ending else len(text)]
        if part.strip():result.append({**block,'text':part})
        if ending:active=False
    return result


def citation_network(papers):
    ids=[p['id'] for p in papers];refs={p['id']:references(p) for p in papers};edges=[]
    for source in papers:
        for target in papers:
            if source['id']==target['id']:continue
            ident=target.get('arxiv_id','');title=target.get('metadata',{}).get('title') or target['title']
            title_key,_=canonical(title)
            for block in refs[source['id']]:
                text=block['text'];match=None;kind=''
                if ident:
                    match=re.search(r'(?<![\d.])'+re.escape(ident)+r'(?:v\d+)?(?![\d.])',text,re.I)
                    if match:at,end=match.span();kind='arxiv_id'
                if not match and len(title_key)>=20:
                    normalized,positions=canonical(text);index=normalized.find(title_key)
                    if index>=0:at=positions[index];end=positions[index+len(title_key)-1]+1;kind='title'
                if kind:
                    quote=text[max(0,at-60):min(len(text),end+100)]
                    edges.append({'source':source['id'],'target':target['id'],'page':block['page'],'block_id':block['id'],'quote':quote,'match':kind});break
    following={i:set() for i in ids};incoming={i:set() for i in ids}
    for edge in edges:following[edge['source']].add(edge['target']);incoming[edge['target']].add(edge['source'])
    n=len(ids);rank={i:1/max(1,n) for i in ids}
    for _ in range(200):
        new={i:.15/max(1,n) for i in ids}
        for source,targets in following.items():
            for target in targets or ids:new[target]+=.85*rank[source]/len(targets or ids)
        delta=sum(abs(new[i]-rank[i]) for i in ids);rank=new
        if delta<1e-11:break
    # Brandes' unweighted directed betweenness, normalized for ordered pairs.
    between={i:0.0 for i in ids}
    for start in ids:
        stack=[];pred={i:[] for i in ids};count={i:0.0 for i in ids};count[start]=1;distance={start:0};queue=collections.deque([start])
        while queue:
            v=queue.popleft();stack.append(v)
            for w in following[v]:
                if w not in distance:distance[w]=distance[v]+1;queue.append(w)
                if distance[w]==distance[v]+1:count[w]+=count[v];pred[w].append(v)
        dependency={i:0.0 for i in ids}
        while stack:
            w=stack.pop()
            for v in pred[w]:dependency[v]+=count[v]/count[w]*(1+dependency[w])
            if w!=start:between[w]+=dependency[w]
    if n>2:between={i:value/((n-1)*(n-2)) for i,value in between.items()}
    ranked=sorted((i for i in ids if incoming[i]),key=lambda i:(rank[i],len(incoming[i])),reverse=True)
    candidates=[]
    if ranked and (max(rank.values())-min(rank.values())>1e-10 or len({len(incoming[i]) for i in ids})>1):
        threshold=rank[ranked[min(len(ranked),max(1,min(5,(n+4)//5)))-1]]
        candidates=[i for i in ranked if rank[i]>=threshold-1e-10]
    nodes=[]
    for index,p in enumerate(papers,1):
        ident=p['id'];indegree=len(incoming[ident]);outdegree=len(following[ident])
        role='局部核心候选' if ident in candidates else '局部叶节点' if not indegree and outdegree else '孤立／未匹配' if not indegree and not outdegree else '网络内部节点'
        graph=p.get('graph') or {}
        label=p.get('metadata',{}).get('title','').strip()
        if len(label)<8 or label.casefold() in ('untitled','untitled document','microsoft word'):label=p['title']
        nodes.append({'id':ident,'number':index,'label':label,'year':year_of(p),'rank':rank[ident],
            'in_degree':indegree,'out_degree':outdegree,'betweenness':between[ident],'role':role,'has_references':bool(refs[ident]),
            'concepts_stale':bool(graph.get('summary_stale')),'concepts':graph.get('nodes',[])[:20],'summary':graph.get('summary',[])})
    components=[];unseen=set(ids)
    while unseen:
        component=set();queue=[next(iter(unseen))]
        while queue:
            v=queue.pop()
            if v in component:continue
            component.add(v);queue.extend((following[v]|incoming[v])-component)
        unseen-=component;components.append(sorted(component))
    return {'nodes':nodes,'edges':edges,'core_ids':candidates,'components':components,
        'density':len(edges)/max(1,n*(n-1)),'reference_coverage':sum(bool(v) for v in refs.values()),
        'note':'箭头：引用方 → 被引用方。仅据所选文献参考文献区的明确标题/arXiv ID 匹配。核心候选要求有内部被引，取 PageRank 前20%（阈值最多5篇），边界同分均保留，全网同分不强分核心。PageRank、入度和有向介数只衡量局部网络，不认定整个领域的基石；叶节点不代表价值低，未匹配不等于未引用。'}


FUTURE=re.compile(r'(?im)^\s*(?:\d+(?:\.\d+)*[.)]?\s+)?(?:future\s+(?:work|directions?|research)|(?:limitations?|conclusions?)[^\n]{0,35}future\s+work|未来(?:工作|方向|研究)|展望)\s*[:：]?[^\n]*$')
LIMIT=re.compile(r'(?im)^\s*(?:\d+(?:\.\d+)*[.)]?\s+)?(?:limitations?|局限性?|研究局限)\s*[:：]?\s*$')


def future_sources(papers):
    rows=[];coverage=[]
    for p in papers:
        matched=[];active=False;kind=''
        for b in p['blocks']:
            found=FUTURE.search(b['text']) or LIMIT.search(b['text'])
            if found:active=True;kind='future_work' if FUTURE.search(b['text']) else 'limitations';start=found.start()
            elif not active:continue
            else:start=0
            end=REF.search(b['text'],start) or END.search(b['text'],start)
            text=b['text'][start:end.start() if end else len(b['text'])]
            if text.strip():matched.append({'paper_id':p['id'],'paper_title':p['title'],**b,'text':text,'kind':kind,'year':year_of(p)})
            if end:active=False
        rows.extend(matched);coverage.append({'id':p['id'],'title':p['title'],'year':year_of(p),'found':bool(matched),'kind':matched[0]['kind'] if matched else 'not_found'})
    return rows,coverage
