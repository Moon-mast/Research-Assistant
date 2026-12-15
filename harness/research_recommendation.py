"""Local content ranking with bounded feedback and traceable text snippets."""
import collections
import math
import re
from urllib.parse import urlsplit
from .research_core import tokens

STOP=set('the a an of and to in for with on is are by as from that this we our it or be at using based paper model method results'.split())


def paper_key(ident):
    return re.sub(r'v\d+$','',ident)


def features(text):
    text=re.sub(r'https?://\S+',' ',text)
    return collections.Counter(t for t in tokens(text) if t not in STOP and len(t)>1)


def github_links(text):
    links=[]
    for raw in re.findall(r'https?://github\.com/[^\s<>"\]]+',text,re.I):
        raw=raw.rstrip('.,;:!?)。；，');p=urlsplit(raw)
        parts=p.path.strip('/').split('/')
        if p.hostname=='github.com' and len(parts)>=2 and all(re.fullmatch(r'[\w.-]+',v) for v in parts[:2]):
            url='https://github.com/'+'/'.join(parts[:2])
            if url not in links:links.append(url)
    return links[:5]


def rank_candidates(items,library,query,feedback,engagement,code_first=True):
    """TF-IDF cosine; likes and clicks transfer interests, dislikes suppress topics."""
    docs=[features(p['text']) for p in library]+[features(i['title']+' '+i['abstract']) for i in items]
    df=collections.Counter(t for d in docs for t in d);n=max(1,len(docs))
    def vector(text):
        return {t:(1+math.log(c))*(1+math.log((n+1)/(df[t]+1))) for t,c in features(text).items()}
    def cosine(a,b):
        dot=sum(v*b.get(t,0) for t,v in a.items())
        return dot/(math.sqrt(sum(v*v for v in a.values())*sum(v*v for v in b.values())) or 1)
    interests=[(p,vector(p['text'])) for p in library]
    signals=[]
    for ident,state in engagement.items():
        vote=feedback.get(ident,0);weight=vote if vote else .15*min(state.get('clicks',0),3)
        if weight and state.get('title'):signals.append((weight,vector(state['title']+' '+state.get('abstract',''))))
    q=vector(query);ranked=[]
    existing={p.get('arxiv_id') for p in library if p.get('arxiv_id')}
    for original in items:
        item=dict(original);v=vector(item['title']+' '+item['abstract']);ident=paper_key(item['id'])
        vote=feedback.get(ident,feedback.get(item['id'],0));matches=sorted([(cosine(v,pv),p) for p,pv in interests],key=lambda pair:pair[0],reverse=True)
        similarity=matches[0][0] if matches else 0;query_match=cosine(q,v)
        preference=max(-.25,min(.25,sum(w*cosine(v,pv) for w,pv in signals)))
        score=.65*similarity+.25*query_match+.2*preference+vote*.4
        links=github_links(item['abstract']+' '+item.get('comment','')+' '+' '.join(item.get('links',[])))
        if code_first and links and (similarity>.015 or query_match>.015):score+=.12
        item.update(feedback=vote,clicks=engagement.get(ident,{}).get('clicks',0),code_urls=links,
                    recommendation_score=round(score,6),in_library=ident in existing,related_papers=[])
        for similarity,p in matches[:2]:
            if similarity<=0:continue
            overlap=sorted(set(features(p['text']))&set(v),key=lambda t:v[t],reverse=True)[:5]
            blocks=p.get('blocks',[])
            best=max(blocks,key=lambda b:sum(v.get(t,0) for t in features(b['text'])),default=None)
            item['related_papers'].append({'id':p['id'],'title':p['title'],'terms':overlap,
                'quote':best['text'][:400] if best else '', 'page':best.get('page') if best else None})
        terms=item['related_papers'][0]['terms'] if item['related_papers'] else []
        sentences=re.split(r'(?<=[.!?。])\s+',item['abstract'])
        excerpt=max(sentences,key=lambda s:sum(vector(s).get(t,0) for t in terms),default='')
        item['content_excerpt']=excerpt[:700]
        item['why']=('与你库中的《'+item['related_papers'][0]['title']+'》内容相关，共同主题：'+', '.join(terms)+'。') if terms else '当前论文库内容关联较弱；按查询相关性及反馈排序。'
        item['code_hint']='发现 GitHub 仓库链接，优先考虑复现；尚未验证仓库归属、完整性或可运行性。' if links else '当前元数据未发现 GitHub 仓库链接，不代表没有代码。'
        item['feedback_hint']='已点赞，提升相关推荐' if vote==1 else '已踩，降低本篇及相似主题权重' if vote==-1 else '已点击，作为弱兴趣信号' if item['clicks'] else ''
        ranked.append(item)
    return sorted(ranked,key=lambda i:i['recommendation_score'],reverse=True)
