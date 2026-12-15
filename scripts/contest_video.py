"""Windows: powershell -NoProfile -File scripts/contest_video_voice.ps1, then py -3.12 -I -B -X utf8 scripts/contest_video.py. No capture or external services."""
from pathlib import Path
from functools import lru_cache
from PIL import Image, ImageDraw, ImageFont
import hashlib, json, math, re, wave, subprocess, sys
import numpy as np
ROOT=Path(__file__).resolve().parents[1]; B=ROOT/'build/contest-video-1215'; R=ROOT/'build/reader-tests'; OLD=ROOT/'build/video-intro'; O=ROOT/'output/contest-1215/video'; O.mkdir(exist_ok=True,parents=True)
NAME='科研小助手_从一句原文出发_1080p'; F=25; SR=22050; S=SR//F
if (O/(NAME+'.mp4')).exists(): raise FileExistsError('Choose a new NAME before publishing again')
SC=[]; chapters=[]; cur=0; caps=[]; audio=[]; meta=[]
def stamp(t):
    s,ms=divmod(round(t*1000/F),1000);return f'{s//3600:02d}:{s//60%60:02d}:{s%60:02d},{ms:03d}'
def split(a,txt):
    # Align punctuation to acoustic pauses in each individual SAPI recording.
    edges=[0]+[m.end() for m in re.finditer('[，。？]',txt[:-1])]+[len(txt)]
    options=[(0,[])] + [(1e9,[])]*(len(edges)-1)
    for j,b in enumerate(edges[1:],1):
        for i,x in enumerate(edges[:j]):
            n=b-x; cost=options[i][0]+(n-18)**2+25
            if n<=30 and cost<options[j][0]: options[j]=(cost,options[i][1]+[b])
    assert options[-1][1],txt
    out=[]; prev=0; start=0
    for b in options[-1][1]:
        if b<len(txt):
            ideal=len(a)*b/len(txt); x=max(start+SR,round(ideal-SR*.85)); y=min(len(a)-SR,round(ideal+SR*.85))
            end=min(range(x,y,110),key=lambda t:np.mean(np.abs(a[t-880:t+880]))+.0009*abs(t-ideal))
        else: end=len(a)
        out.append((round(start/S),txt[prev:b])); start=end;prev=b
    return out
for line in Path(__file__).with_name('contest_video_story.txt').read_text('utf8').splitlines():
    if not line: continue
    if line.startswith('#'):
        chap=line[2:];chapters.append((cur,chap));continue
    k,title,sub,txt=line.split('|')
    with wave.open(str(B/(k+'.wav'))) as w:
        assert (w.getframerate(),w.getnchannels(),w.getsampwidth())==(SR,1,2)
        a=np.frombuffer(w.readframes(w.getnframes()),'<i2').astype(float)
    a=np.pad(a,((SR if k=='open' else 0),(SR if k=='end' else 0))); n=math.ceil(len(a)/S);a=np.pad(a,(0,n*S-len(a)))
    ss=split(a,txt); SC.append((k,title,sub,chap,n,ss,cur)); audio.append(a.astype('<i2').tobytes())
    for i,(f,t) in enumerate(ss):
        end=ss[i+1][0] if i+1<len(ss) else n
        caps.append(f'{len(caps)+1}\n{stamp(cur+f)} --> {stamp(cur+end)}\n{t}\n')
    cur+=n
assert 300*F<=cur<=480*F
print(len(SC),cur/F,len(caps),flush=True)
with wave.open(str(B/'voice.wav'),'wb') as q:
    q.setparams((1,2,SR,0,'NONE',''));q.writeframes(b''.join(audio))
(B/'captions.srt').write_text('\n'.join(caps),encoding='utf-8-sig');(B/'chapters.txt').write_text(';FFMETADATA1\n'+''.join(f'[CHAPTER]\nTIMEBASE=1/25\nSTART={a}\nEND={b}\ntitle={t}\n' for (a,t),(b,_) in zip(chapters,chapters[1:]+[(cur,'')])),encoding='utf8')
(B/'timeline.json').write_text(json.dumps(SC,ensure_ascii=False,indent=1),encoding='utf8')
if 'voice' in sys.argv: sys.exit()
# Source rectangle, evidence highlight, editorial margin note. Never draw over the words.
L='local-selection'; E='local-evidence'; T='research-team';P='parallel';A='layout'
UI={
'hero':(L,(856,288,1436,503),(870,330,1410,365),'数量  /  型号'),
'hero2':(L,(612,230,1442,875),(864,327,1421,369),'第 7 页'),
'reader':(L,(30,46,1450,882),(610,215,1444,874),'目录与正文'),
'outline':(L,(614,514,870,874),(638,807,857,843),'5.2  硬件与训练安排'),
'source':(L,(857,284,1443,506),(870,330,1417,366),'一台机器  /  八块显卡'),
'source2':(L,(608,207,1447,870),(864,311,1433,501),'正文选区'),
'consent':(L,(857,465,1444,706),(870,503,1430,542),'确认后才发出请求'),
'translate':(L,(859,493,1442,693),(870,606,1409,651),'核对数字与型号'),
'answer':(L,(859,575,1442,813),(873,684,1423,786),'两个问题  /  两项回答'),
'answer2':(L,(853,320,1440,864),(869,762,1122,805),'回到原文'),
'parallel':(P,(284,200,1443,833),(310,333,1432,400),'第 9 段'),
'parallel2':(P,(304,309,1443,752),(876,331,1432,450),'译文更长'),
'mobile':('selection-mobile',(0,0,420,820),(25,352,397,478),'窄屏测试  /  420 px'),
'layout':(A,(104,61,1368,844),(145,194,695,426),'左栏  /  右栏'),
'layout2':(A,(122,291,1237,728),(152,438,443,566),'回原页核对'),
'evidence':(E,(254,328,1161,792),(276,655,633,705),'回答与引用编号'),
'recheck':(E,(270,365,1134,647),(288,473,858,510),'两条引句均能定位'),
'verify':(E,(267,437,1140,731),(279,588,976,630),'位置匹配不等于语义正确'),
'team':(T,(261,329,1169,872),(290,544,1133,795),'模拟模型  /  审查记录'),
'plan':(T,(283,526,977,803),(298,581,843,670),'第一轮  /  方法'),
'feedback':(T,(290,578,933,797),(302,666,892,725),'第 4、5 行  /  补检'),
'accept':(T,(273,637,1105,875),(300,722,833,787),'第二轮  /  交付'),
'back':(L,(859,295,1444,497),(869,330,1418,366),'8 NVIDIA P100 GPUs')}
# Category, main observation, three evidence lines, attribution.
D={
'cache':('实测','0 次新增模型请求','同一选段，再次点击翻译','检测翻译任务的实际请求数','model_requests = 0','real-edge.log  /  reader_local_ui_check.cjs'),
'scope':('示意','从选段到论文库','选段提问    /    只读当前选中的文字','论文问答    /    选定论文和页码','多篇对比    /    对照不同来源的引句','科研任务  /  范围示意'),
'preview':('示意','预览与生成分开','01    选论文，填页码和问题','02    估算，展开本机检索到的候选','03    确认后运行，调用已配置模型','本地预览不调用生成模型'),
'lex':('示意','P100','问题里的型号   /   P100','原句里的型号   /   8 NVIDIA P100 GPUs','匹配具体术语、缩写和数字','词项召回  /  原句摘自第 7 页'),
'vec':('示意','training    /    trained','training hardware GPU','We trained our models …','子词重叠是线索，不保证语义相同','算法示意  /  非神经重排器'),
'fuse':('示意','合并候选，再重排','词项排名    +    本地向量排名','按名次融合    /    RRF','再检查词项覆盖、数值等特征','候选分数不代表结论可信度'),
'trace':('记录','training hardware GPU','第 1 项    /    第 7 页','第 2 项    /    第 8 页','第 3、4 项    /    第 7 页、第 1 页','rag-acceptance.log  /  1706.03762v1'),
'queries':('记录','同一篇论文，七个目标','训练硬件    /    优化器    /    英德翻译得分','多头注意力    /    位置编码','标签平滑    /    学习率调度','hybrid_retrieval_check.py  /  预设目标文本'),
'hits':('记录','前 4 项目标文本命中','词项检索    /    文本块','混合检索    /    片段','同一份样本，不是问答正确率','rag-acceptance.log  /  7 个查询'),
'bytes':('记录','返回原文总量','词项检索    /    文本块','混合检索    /    片段','仅统计返回的原文字节，不含提示词','rag-acceptance.log  /  UTF-8 字节'),
'limits':('记录','这次，命中相同，原文更短','仅一篇论文，七个预设查询','未评估最终问答正确率','没有测量延迟或实际费用','样本边界  /  1706.03762v1'),
'counter':('示意','8 块显卡，还是 8 台机器？','原句    /    one machine with 8 NVIDIA P100 GPUs','正解    /    一台机器，八块显卡','误读    /    八台机器','人工构造反例  /  非模型输出'),
'fail':('实测','第一次记录：信息不全','选段问答    /    只回答了 8','论文问答    /    引句检查未通过，拒绝保存',"Public sample failures ['ask', 'qa']",'local-llm.log  /  第 7 页'),
'pass':('实测','复测：数量、型号和出处','选段问答    /    8   ·   NVIDIA P100','论文问答    /    8 NVIDIA P100 GPUs.','Public sample failures []','local-proof.log  /  real-edge.log'),
'claim':('示意','陈述和引句是什么关系？','引句支持    /    材料给出了相应依据','相反证据    /    先核对对象和条件','证据不足    /    不能据此断言错误','核验类别示意  /  不查询外部数据库'),
'claimcase':('样例','82.5%','对象    /    The baseline model','指标    /    accuracy','范围    /    Dataset A','reader_local_inference_check.py  /  人工测试句'),
'claimresult':('样例','核验结果：引句支持','The baseline model achieved','82.5% accuracy on Dataset A.','不要改写成在所有数据集上的表现','local-llm.log  /  claim 1  引句支持'),
'roles':('测试','五个模型步骤','规划  1 次    /    分析  2 次    /    审查  2 次','另有两次本地检索','同一配置模型，不同请求','research_agents_ui_check.cjs  /  模拟响应'),
'stop':('示意','通过、修订，或停止','缺材料    /    回到检索','表达或依据有问题    /    退回修订','审查未通过    /    保留过程，不交付草稿','协作流程示意  /  最多三轮'),
'reconnect':('示意','先找原任务','临时断线    /    重新查询任务状态','程序重启    /    手动选择继续','重新开始    /    从头执行，可能重复计费','恢复流程示意  /  取消不能撤回已发送的请求'),
'checkpoint':('测试','第 2 次请求失败','已完成的分块    /    1','已用的请求    /    2','重启后发现原任务断点','research_checkpoint_check.py  /  图谱故障注入'),
'resume':('测试','复用 1 块，累计 3 次请求','恢复前    /    2 次请求已计入','恢复后    /    cache_hits = 1','任务完成    /    used = 3','regressions-final.log  /  图谱重启用例通过'),
'guard':('示意','先核对配置，再继续','模型是否相同？','论文的修订版本是否一致？','已用请求预算不会因为继续而归零','恢复条件示意  /  断点保存在本机'),
'exportfail':('测试','报告已保存，导出失败','故障注入    /    fixture export failure','任务状态    /    failed','已保存的报告    /    3 份','research_checkpoint_check.py  /  双语流程用例'),
'exportproof':('测试','继续后，仍然是 3 份报告','新发模型请求    /    0','完成导出    /    PDF  +  DOCX','任务状态    /    completed','regressions-final.log  /  导出恢复用例通过')}
V={'library':30,'network':22,'compare':24,'workflow':29,'export':23}
for file,marks in {'rag-acceptance.log':['[7, 8, 7, 1]','7 7 of 7','71304 23215'],'real-edge.log':['real isolated CPU model'],'local-proof.log':['Public sample failures []'],'local-llm.log':["['ask', 'qa']",'引句支持'],'regressions-final.log':['test_graph_cache_revalidated_after_restart_and_no_secret','test_pipeline_export_failure_resumes_without_model_or_duplicates']}.items():
    log=(R/file).read_text('utf8');assert all(m in log for m in marks),file
INK='#0D2431';TEAL='#48E2C3';PAPER='#F5F4ED';MUTED='#A7BEC7';GOLD='#FFD482';NAVY='#163747';RED='#FFB19F'; W=1920;H=1080
@lru_cache(None)
def font(n,b):return ImageFont.truetype('C:/Windows/Fonts/'+('msyhbd.ttc' if b else 'msyh.ttc'),n)
def text(d,x,y,t,n,c=PAPER,b=False,maxw=1750,anchor='lm'):
    while font(n,b).getlength(t)>maxw:n-=1
    assert n>=17,(t,n);d.text((x,y),t,fill=c,font=font(n,b),anchor=anchor)
@lru_cache(10)
def load(p):return Image.open(p).convert('RGB')
def rect(d,x,y,w,h,color,r=0):d.rounded_rectangle((x,y,x+w,y+h),r,fill=color)
def paste(im,p,area,box=None,focus=None):
    pic=load(p);pic=pic.crop(box) if box else pic.copy();x,y,w,h=area;scale=min(w/pic.width,h/pic.height);wid,hei=round(scale*pic.width),round(scale*pic.height);x+=(w-wid)//2;y+=(h-hei)//2
    pic=pic.resize((wid,hei),Image.Resampling.LANCZOS);d=ImageDraw.Draw(im);rect(d,x-7,y-7,wid+14,hei+14,'#6B8791',8);im.paste(pic,(x,y))
    if focus:
        pos=[round((v-box[i%2])*scale)+(x if i%2==0 else y) for i,v in enumerate(focus)]
        d.rounded_rectangle(pos,9,outline='#007E73',width=5)
        rect(d,pos[0]-3,pos[1],7,pos[3]-pos[1],'#007E73',3)
def draw(k,title,sub,chap,phase,frame=None):
    im=Image.new('RGB',(W,H),INK);d=ImageDraw.Draw(im);note='';label='';c=TEAL
    if k in UI:
        p,box,focus,note=UI[k];label='本机模型实测  /  界面截图' if p in [L,E] else '界面测试  /  模拟材料';c=TEAL if p in [L,E] else GOLD
    elif k in V:label='早期界面录屏  /  测试样例';c=GOLD
    elif k in D:
        typ,lead,a,b,z,ref=D[k];label={'实测':'本机模型实测  /  记录摘编','测试':'模拟测试  /  结果摘编','样例':'本机模型实测  /  人工样例','记录':'公开样本  /  检索实测','示意':'讲解示意  /  非运行画面'}[typ];c=GOLD if typ in ['测试','样例','示意'] else TEAL
    else:label='公开论文  /  本机模型实测'
    # Folio and section rail.
    for j in range(3):rect(d,80+j*11,43-j*4,6,21+j*4,TEAL,2)
    text(d,133,53,'科研小助手',29,PAPER,True);text(d,345,54,chap,26,MUTED)
    text(d,1836,54,label,27,c,True,620,'rm');rect(d,77,96,1764,2,'#30505E')
    if k in ['open','end']:
        for j in range(12):
            for m in range(12):d.ellipse((1220+j*51,150+m*60,1224+j*51,154+m*60),fill='#315362')
        for j in [2,1,0]:rect(d,1200+28*j,201-21*j,510,622,['#F8F8F1','#6BE1C5','#29655F'][j],16)
        text(d,1250,274,'05   /   TRAINING',31,'#286663',True);text(d,1250,354,'5.2    Hardware',43,INK,True)
        for j,w in enumerate([369,412,327,394,341,377,288]):rect(d,1253,432+j*40,w,9,'#BDC8C7',4)
        rect(d,1239,496,436,58,TEAL,3);text(d,1252,524,'8 NVIDIA P100 GPUs',34,INK,True)
        text(d,1250,766,'1706.03762v1    /    p. 7',27,'#286663');text(d,90,247,'研究阅读    /    第三阶段',34,TEAL,True)
        text(d,80,424,'科研小助手',130,PAPER,True);text(d,87,585,'从一句原文出发',77,TEAL if phase else PAPER,True)
        text(d,91,766,'阅读    /    混合检索    /    核验    /    协作    /    恢复',32,MUTED);text(d,1840,898,'论文摘句排版示意    ·    Attention Is All You Need',23,MUTED,False,850,'rm')
    else:
        text(d,78,162,title,52,PAPER,True,900);text(d,1838,169,sub,31,MUTED,False,785,'rm')
        if k in UI:
            tall=(box[2]-box[0])/(box[3]-box[1])<1.65
            if tall:
                rect(d,82,258,67,7,c,3);text(d,81,340,'画面焦点',28,c,True);text(d,78,424,note,45,PAPER,True,592)
                text(d,82,748,'SOURCE   /   '+('PUBLIC PAPER' if p in [L,E] else 'UI TEST'),24,MUTED,True)
                text(d,82,800,'1706.03762v1   ·   第 7 页' if p in [L,E] else p+'.png',29,PAPER,False,570)
                area=(671,238,1132,632)
            else: area=(82,233,1756,579);text(d,82,872,note,31,c,True,870);text(d,1835,872,'1706.03762v1   /   p. 7' if p in [L,E] else p+'.png',24,MUTED,False,740,'rm')
            paste(im,R/(p+'.png'),area,box,focus if phase else None)
        elif k in V:
            p=OLD/f'capture-{k}'/f'{frame:05}.jpg';pic=load(p).copy()
            if k=='export' and 0<=frame<=10:
                dd=ImageDraw.Draw(pic);rect(dd,289,319,900,39,'#F2F5F5');text(dd,304,338,'导出位置已遮挡',19,INK)
            pic=pic.crop((49,0,1470,719));pic=pic.resize((1323,669),Image.Resampling.LANCZOS);im.paste(pic,(516,227));rect(d,85,275,60,7,GOLD,3)
            for j,s in enumerate({'library':['20 篇','测试论文'],'network':['选择连线','检查引用'],'compare':['两篇对比','回到原文'],'workflow':['一键流程','分步执行'],'export':['PDF','Word']}[k]):text(d,81,366+j*88,s,56,GOLD if j==phase else PAPER,True,409)
            text(d,85,840,'原始录屏  /  变速节选',24,MUTED)
        else:
            rect(d,81,248,1758,625,NAVY,22);rect(d,132,308,65,6,c,3);text(d,132,396,lead,68,PAPER,True,1604)
            if k in ['hits','bytes']:
                for j,(s,val,ratio) in enumerate(zip([a,b],['7 / 7','7 / 7'] if k=='hits' else ['71,304 B','23,215 B'],[1,1 if k=='hits' else 23215/71304])):
                    y=530+j*94;text(d,140,y,s,31,PAPER,True,408);rect(d,570,y-15,881,30,'#284C5C',7);rect(d,570,y-15,round(881*ratio),30,c if j==phase else '#7798A6',7);text(d,1756,y,val,38,PAPER,True,270,'rm')
                text(d,138,738,z,31,MUTED)
            else:
                for j,s in enumerate([a,b,z]):
                    y=526+j*96;hot=j==phase;rect(d,137,y-20,6,40,c if hot else '#567A89',2);text(d,180,y,s,39,c if hot else PAPER,hot,1560)
            text(d,136,814,ref,25,MUTED,False,1585)
    rect(d,0,932,W,148,'#061923');return im
# Use a variable-duration image list for native captures and staged callouts, then make a CFR master.
playlist=['ffconcat version 1.0'];num=0
for k,title,sub,chap,n,ss,start in SC:
    events={0:0};v=k in V
    if v:events={round(i*n/V[k]):i for i in range(V[k])}
    elif k in D:
        events={0:0,n//2:1} if k in ['hits','bytes'] else {0:0,round(n*.35):1,round(n*.69):2}
    else:events={0:0,round(n*.26):1}
    times=sorted(set(events)|set(t for t,s in ss));prev=-1
    for t,end in zip(times,times[1:]+[n]):
        val=events[max(u for u in events if u<=t)];phase=int(t>n*.42) if v else val
        if (phase,val)!=prev:base=draw(k,title,sub,chap,phase,val if v else None);prev=(phase,val)
        im=base.copy();d=ImageDraw.Draw(im);cap=[s for f,s in ss if f<=t][-1]
        text(d,960,995,cap,46,'#FFFFFF',True,1730,'mm');rect(d,0,1072,W,8,'#25434D');rect(d,0,1072,round(W*(start+end)/cur),8,TEAL)
        fname=f'f{num:04}.png';im.save(B/fname,compress_level=1);playlist.extend([f'file {fname}',f'duration {(end-t)/F:.3f}']);num+=1
        if t==times[-1]:meta.append((k,fname))
playlist.append('file '+fname);(B/'frames.ffconcat').write_text('\n'.join(playlist)+'\n',encoding='ascii');(B/'keyframes.json').write_text(json.dumps(meta),encoding='utf8');print('frames',num,flush=True)
if 'preview' in sys.argv:sys.exit()
def run(*cmd):subprocess.run(cmd,cwd=B,check=True)
# Assembled score is from the project's procedural synthesizer. Keep narration well above music.
T=cur/F
run('ffmpeg','-nostdin','-y','-hide_banner','-loglevel','warning','-i','voice.wav','-i',str(ROOT/'build/video-v2/score.wav'),'-filter_complex',f'[0:a]highpass=f=70,loudnorm=I=-17:TP=-2:LRA=8,aresample=48000,pan=stereo|c0=c0|c1=c0[v];[1:a]atempo=0.94,volume=0.29,afade=t=out:st={T-6}:d=5.7[b];[v][b]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.93:level=0:latency=1[a]','-map','[a]','-c:a','aac','-b:a','192k','-ar','48000','mix.m4a')
run('ffmpeg','-nostdin','-y','-hide_banner','-loglevel','warning','-threads','3','-f','concat','-safe','1','-i','frames.ffconcat','-i','mix.m4a','-f','ffmetadata','-i','chapters.txt','-map','0:v','-map','1:a','-map_chapters','2','-vf','fps=25,scale=out_color_matrix=bt709,format=yuv420p','-colorspace','bt709','-color_primaries','bt709','-color_trc','bt709','-t',str(T),'-c:v','libx264','-threads','7','-preset','veryfast','-crf','16','-g','100','-c:a','copy','-metadata:s:a:0','language=zho','-metadata','title=科研小助手 · 从一句原文出发','-movflags','+faststart','master.mp4')
info=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_format','-show_streams','-show_chapters','-of','json','master.mp4'],cwd=B));(B/'probe.json').write_text(json.dumps(info,indent=2,ensure_ascii=False),encoding='utf8');v,a=info['streams'][:2];assert [v['codec_name'],v['width'],v['height'],int(v['nb_frames']),a['codec_name'],a['channels']]==['h264',1920,1080,cur,'aac',2];assert abs(float(a['duration'])-T)<.06 and len(info['chapters'])==6
run('ffmpeg','-nostdin','-v','error','-xerror','-threads','5','-i','master.mp4','-map','0:v:0','-map','0:a:0','-f','null','NUL')
for fn,ext in [('captions.srt','.srt'),('master.mp4','.mp4')]:
    with (O/(NAME+ext)).open('xb') as h:h.write((B/fn).read_bytes())
print(T,hashlib.sha256((B/'master.mp4').read_bytes()).hexdigest(),O/NAME,flush=True)
