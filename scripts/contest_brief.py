"""Build only in the contest staging tree; publish after validation with --publish."""
import os, sys, re, json, shutil, hashlib, subprocess
from pathlib import Path
from xml.sax.saxutils import escape
ROOT = Path(__file__).resolve().parents[1]
STAGE = ROOT/'build/contest-brief-1215'
STAGE.mkdir(parents=True, exist_ok=True)
OLD = ROOT/'build/project-intro-pdf-20261207'
OUTPUT = ROOT/'output/contest-1215/pdf/科研小助手_技术方案.pdf'
PDF_SKILL_DIR = Path(os.environ.get('PDF_SKILL_DIR',str(Path.home()/'.zcode/cli/plugins/cache/zcode-plugins-official/pdf/0.2.11/skills/pdf')))
sys.path[:0] = [str(PDF_SKILL_DIR/'scripts'),str(STAGE/'deps')]
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics as fm
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, Table, TableStyle, Flowable
from pypdf import PdfReader, PdfWriter
from pdf import install_font_fallback
from cover_render import render_cover
from PIL import Image

W,H = A4
M=46
CW=W-M*2
# palette.cascade --title 科研小助手技术方案 --mode minimal
violet,ink,muted,shade = '#4e2ead','#242320','#625b44','#f2f1ef'
A,B,D,S=map(colors.HexColor,(violet,ink,muted,shade))
white=colors.white
for name,font in [('UniSong','msyh.ttc'),('UniHei','msyhbd.ttc')]:
    fm.registerFont(TTFont(name,'C:/Windows/Fonts/'+font,subfontIndex=0))
fm.registerFontFamily('UniSong',normal='UniSong',bold='UniHei')
install_font_fallback()
legacy=(OLD/'text-check.txt').read_text(encoding='utf-8')
assert all(x in legacy for x in ('科研小助手','交互层','证据','图谱','研究者'))
project=legacy.splitlines()[1].strip()


def split(s,width,font,sz):
    # Set CJK line ends from embedded glyph metrics, retaining Latin identifiers.
    lines=[]
    for raw in s.split('\n'):
        row=''
        for token in re.findall(r'[a-zA-Z0-9][a-zA-Z0-9_@./+%-]*|.',raw):
            if row and fm.stringWidth(row+token,font,sz)>width-.9:
                keep=''
                if token in '，。！？；：、）》】”」％' or row.endswith(tuple('（《【“「')):
                    keep=row[-1];row=row[:-1]
                lines.append(row.rstrip());row=keep
            row=(row+token).lstrip()
        lines.append(row)
    return '<br/>'.join(escape(x) for x in lines)


def para(s,size=14,lead=23,col=B,bold=False,width=CW):
    font='UniHei' if bold else 'UniSong'
    return Paragraph(split(s,width,font,size),ParagraphStyle('text',fontName=font,fontSize=size,leading=lead,textColor=col,wordWrap='CJK',splitLongWords=True))


def sub(s):return para(s,18,27,B,True)

def table(headers,rows,ratios):
    widths=[CW*x for x in ratios];widths[-1]=CW-sum(widths[:-1]);assert sum(widths)<=CW+.001
    data=[]
    for i,row in enumerate([headers]+rows):
        assert len(row)==len(widths)
        data.append([para(t,12 if i else 11.5,18 if i else 17,A if j==0 or not i else B,not i or j==0,widths[j]-18) for j,t in enumerate(row)])
    t=Table(data,colWidths=widths,repeatRows=1,hAlign='CENTER')
    t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),S),('LINEABOVE',(0,0),(-1,0),1,A),('LINEBELOW',(0,1),(-1,-1),.8,S),('VALIGN',(0,0),(-1,-1),'MIDDLE')]+[(p+'PADDING',(0,0),(-1,-1),v) for p,v in [('LEFT',9),('RIGHT',9),('TOP',8),('BOTTOM',8)]]))
    return t


def note(label,text):
    t=Table([[para(label,12,19,A,True,77),para(text,12.5,19,B,False,CW-119)]],colWidths=[95,CW-95],hAlign='CENTER')
    t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,-1),S),('VALIGN',(0,0),(-1,-1),'TOP'),('LINEBEFORE',(0,0),(0,0),2,A)]+[(k+'PADDING',(0,0),(-1,-1),v) for k,v in [('LEFT',11),('RIGHT',9),('TOP',11),('BOTTOM',11)]]))
    return t


def label(c,x,y,text,size=11,col=B,bold=False,width=CW,align='left'):
    font='UniHei' if bold else 'UniSong'
    assert fm.stringWidth(text,font,size)<=width+.1,(text,width)
    c.setFont(font,size);c.setFillColor(col)
    {'left':c.drawString,'right':c.drawRightString,'center':c.drawCentredString}[align](x,y,text)


class Strip(Flowable):
    def __init__(self,*items,process=False):
        super().__init__();self.width=CW;self.height=74;self.items=items;self.process=process
    def draw(self):
        c=self.canv;pad=21 if self.process else 0
        w=(CW-pad*(len(self.items)-1))/len(self.items)
        if self.process:
            c.setFillColor(S);c.roundRect(0,2,CW,70,4,stroke=0,fill=1)
        for i,(val,desc) in enumerate(self.items):
            x=i*(w+pad)
            if self.process:
                if i:
                    c.setStrokeColor(A);c.setLineWidth(.9);c.line(x-17,37,x-4,37);c.line(x-9,41,x-4,37);c.line(x-9,33,x-4,37)
            elif i:
                c.setStrokeColor(S);c.setLineWidth(1.5);c.line(x,6,x,68)
            label(c,x+w/2,42,val,15 if self.process else 23,A,True,w-4,'center')
            label(c,x+w/2,16,desc,10.8,D,False,w-4,'center')


def flow(*items):return Strip(*items,process=True)


class Bars(Flowable):
    def __init__(self):super().__init__();self.width=CW;self.height=115
    def draw(self):
        c=self.canv
        for i,(key,val) in enumerate([('调整前',36),('调整后',91)]):
            y=81-39*i;w=val*3.73
            label(c,0,y,key,12,D,True);c.saveState();c.setFillColor(A);c.setFillAlpha(.42 if not i else 1);c.roundRect(74,y-4,w,19,2,stroke=0,fill=1);c.restoreState();label(c,w+85,y-1,str(val)+' 条',14,A,True)
        label(c,0,5,'图 1   同一组论文的内部引用匹配量。横条从零开始，长度代表匹配条数。',11,D)


class Layers(Flowable):
    def __init__(self):super().__init__();self.width=CW;self.height=217
    def draw(self):
        c=self.canv
        for i,(key,desc) in enumerate([('交互层','WebView2  阅读器、任务面板、图谱与证据定位'),('应用层','Python 桥接接口、任务编号、进度、取消与恢复'),('科研编排层','取证、生成、引句校验、协作审查与文档导出'),('能力与数据层','本机解析和索引、论文及断点存储、模型适配器')]):
            y=self.height-43-i*58;c.setFillColor(S);c.roundRect(0,y,CW,43,3,fill=1,stroke=0)
            label(c,14,y+16,key,13,A,True,111);label(c,135,y+16,desc,12.5,B,False,CW-140)
            if i<3:
                c.setStrokeColor(A);c.setLineWidth(.85);x=65;c.line(x,y-2,x,y-13);c.line(x-4,y-9,x,y-13);c.line(x+4,y-9,x,y-13)


sections=['项目概述','需求分析','系统架构设计','AI 技术方案','核心功能实现','技术创新与应用创新','测试与部署','总结与展望']
pages=[]

def page(ch,title,lead,*parts,source):
    pages.append((ch,title,lead,parts,source))


def content():
    page(1,'从一句结论回到论文原文','读到“新模型得分更高”时，研究者需要知道：比较的是哪个任务？基线是哪一版？原表的哪一行支持这句话？',
        para('科研小助手是一款面向学生和研究人员的 Windows 桌面应用。用户先选定论文与页码，查看候选原文，再决定是否交给模型生成回答。系统保留引句、页码和来源，供用户回到原页检查。'),
        flow(('选定材料','论文与页码'),('检索原文','预览候选段'),('生成答复','附原文引句'),('人工复核','对照原页')),
        sub('目录'),
        table(['章节','阅读重点','起始页'],[['概述与需求','研究场景、任务与判断标准','P. 02'],['架构与 AI','数据流、选型、混合检索、生成与恢复','P. 04'],['核心功能','入库、精读、翻译、核验、协作、写作','P. 09'],['创新与验证','技术及应用创新、历史测量、部署方法','P. 16'],['总结与展望','已知局限及下一轮验证设计','P. 20']],[.23,.6,.17]),
        note('适用范围','以下功能按当前工作区源码说明。历史测试另列样本和口径，不代表最新安装包、在线服务或真实模型的整体表现。'),source='项目说明、科研工作流说明及桌面端实现')
    page(2,'研究者要完成哪些任务','以组会前整理一组相关论文为例。研究者要读懂关键段落、比较实验条件，还要让同伴能够复查综述中的每个数字。',
        table(['需求','使用动作','判断标准'],[
        ['建库与去重','批量导入改名副本、不同版本和扫描件。','区分同文件与相似版本，标明缺字页，由用户决定保留哪一份。'],
        ['精读与翻译','按章节定位，选中原句翻译，核对中英文术语。','原句可找回，两栏能对齐；换页后旧结果不能绑定新选区。'],
        ['问答与比较','先找单篇参数，再比较两篇论文的方法。','引句来自所选范围。缺一方的依据时，不能据此判定优劣。'],
        ['发现与综述','从参考文献扩展阅读，检查所选论文之间的联系。','可区分书目命中、库内引用关系与模型推测。'],
        ['写作与复查','整理结构、数据图表及待验证的研究方向。','能分辨原文事实、计算结果与建议，保留可编辑文档。']],[.21,.37,.42]),
        sub('长任务还要能安全中止'),
        para('网络中断后，用户需要知道哪些步骤已经完成、重试是否会再次计费。任务开始前应展示范围和请求估算；失败后保留已完成阶段，恢复时核对资料是否变化。'),
        note('用户与范围','目标用户是独立管理文献的学生或研究者。下文的“协作”指模型角色之间的分工，不表示多人同时编辑或跨用户共享论文库。'),source='赛题第 1 节产品功能、第 2 节测试数据')
    page(3,'桌面端如何组织科研任务','前端负责选择材料和查看证据。后端负责读写论文、控制请求、校验结果。模型返回的文字不会直接成为图谱指标或文件操作指令。',
        Layers(),
        sub('从一段引文看数据如何流转'),
        para('入库时，程序为论文和文本块分配标识，另存页码与提取内容。检索只从选定范围取块。生成阶段交回来源编号和引句，程序据此查找原块、恢复页码，并把可核对的引句快照写入成果。'),
        para('阅读器通过任务编号取回状态。用户切换论文时，原任务仍指向自己的资料；删除、版本选择和断点复用还要核对修订信息。外部另存的文件与库内成果分别管理。'),
        note('数据边界','解析、OCR、排序和图计算在本机进行。若使用远程模型，所需问题和论文片段会离开本机；公开书目查询是另一类联网操作。'),source='桌面桥接层、论文工作区、科研编排与导出模块')
    page(4,'AI 选型理由与集成方式','语言模型适合解释和归纳；页码、引句、统计值和网络指标需要能够重算。系统按任务选择不同工具。',
        table(['技术选择','适合的任务','取舍与限制'],[
        ['兼容接口模型','通过 OpenAI 兼容接口完成翻译、比较和报告起草。','可更换服务，但应逐端点验证结构化响应、时延与数据政策。'],
        ['本地 1.5B 模型','经本机回环服务接入；短问答用片段编号返回依据。','须另备权重与服务程序。缩短上下文可降低输入负担，也会损失细节。'],
        ['本地混合检索','按论文建索引，兼顾专名、数字、词形变化和局部共现。','不需要外部向量数据库。短文或跨语言改写仍可能漏检。'],
        ['文档解析','优先读取文字层；稀疏图像页可用 Windows OCR 补充。','受语言包和分辨率影响，数学上下标不能依赖纯文本还原。'],
        ['确定性算法','用程序校验引句、计算图指标及生成实验统计。','可以复算，但输入遗漏或误识别仍会影响结论。']],[.235,.37,.395]),
        sub('接口适配到任务，而非只改提示词'),
        para('针对本机小模型，部分问答、核验和审查请求使用严格的 JSON 字段约束。通用模型可返回逐字引句。两条路径都要经过后端检查，不能把接口返回成功当作内容正确。'),
        note('本地推理','模型清单记录约 15.4 亿参数，已合并适配器，采用 GGUF Q4_K_M 量化。应用通过本机 18080 端口接入，不需要额外运行 Ollama。'),source='本机模型清单、结构化输出、论文问答及解析模块')
    page(4,'混合检索如何选出证据','查询“训练用了什么 GPU”时，硬件型号可能只在正文出现。先在每篇论文中找候选，再按问题重排，避免让摘要占满输入。',
        flow(('查询扩展','原词与术语'),('双路召回','词项与向量'),('排名融合','RRF'),('特征重排','选段与去重')),
        sub('两路候选使用同一套名次尺度'),
        para('BM25 依据词项频率、稀有程度和文本长度打分。另一条路径计算子词向量余弦相似度；条件允许时，在本篇语料上拟合潜在语义分析模型（LSA），补充词项共现信息。'),
        para('每路取前 48 个候选中的有效项。倒数排名融合（RRF）把第 r 名的贡献记作 1 / (30 + r)，同一段在两路的贡献相加。这样，无需直接相加量纲不同的原始分数。'),
        table(['重排考虑','具体作用'],[['原词与近邻','保留原词权重，考虑稀有词覆盖、词距、完整短语和数字匹配。'],['多样性','跳过完全重复的文本，适度降低同块后续候选的优先级，同时保留与解释相邻的强证据。'],['范围说明','分篇选段，标出弱匹配。比较批次至少含两篇，不代表穷举了所有论文配对。']],[.24,.76]),
        note('分数的含义','排序分数帮助选择先读哪一段，不是答案置信度。这里使用本地特征重排，未使用预训练神经重排模型。'),source='本地检索索引、排名融合与候选重排实现')
    page(4,'从候选段到可复核的回答','检索负责找到可能相关的段落，生成负责组织语言。两者之间，用户可以在本机预览候选片段、页码和得分，再启动模型。',
        sub('示例：如何回答关于训练设备的追问'),
        table(['处理步骤','信息与检查'],[['限定问题','选中目标论文，明确问的是基础模型还是大型模型。若上一问针对同一选段，可沿用受限的对话上下文。'],['辨别证据','同时寻找设备型号、数量和训练配置。出现一个型号，不能证明所有实验都用了同一套设备。'],['解析回答','一般问答接收论文编号、块编号和引句。本机小模型可返回片段编号，由程序从当前窗口原样取回文本。'],['拒绝错配','核对来源是否属于本批，归一化后检查引句是否出自原块。重复、错配或无法定位的问答引句会导致拒绝保存。']],[.225,.775]),
        sub('多组材料怎样合并'),
        para('至少两组提供有效依据时，系统先对原文引句去重。若全部引句都能放进一次输入，最多追加一次综合请求；否则保留分组回答并解释原因。综合时使用核对过的原句，不靠回答之间的多数表决。'),
        note('证据不足','应写“当前片段未提供设备数量”，并建议扩大页码或调整问题。不能据此断言整篇论文没有写明数量。'),source='论文问答、来源匹配与多组综合实现；示例说明处理方式，不是实测答案')
    page(4,'优化策略：限制成本并恢复任务','对长文分块，对单次请求限时，对整个工作流限制调用总量。三者分别控制输入规模、等待时间和累计开销。',
        Strip(('9 000','常规输入预算 / 字节'),('4 500','本地小模型 / 字节'),('2 048','工作流请求上限 / 次')),
        para('输入按 UTF-8 字节保守估算，不等于模型的词元数。用户设置可进一步缩小预算。长文先按页码分块，摘要过长则分层综合，每层继续引用原始证据。'),
        table(['异常','系统行为'],[['超时或断流','请求、退避和流式接收共用时限。单块尝试次数取“1 加配置重试数”和 3 的较小值；已展示的流式文字不自动重放。'],['写入失败','关联持久化断点时，先记录请求额度，再发出请求。若额度记录写入失败，本次不发出请求。'],['界面断线','重新查询原任务编号。重启后由用户选择继续或重新开始；继续时沿用已用额度并校验缓存。'],['资料已变','对照论文内容和修订、模型端点、任务参数及相关术语规则。指纹不一致或缓存损坏时不复用相应结果。']],[.22,.78]),
        note('取消的限度','取消可阻止后续步骤，不能撤销服务商已经接收或计费的请求。重新开始可能再次产生费用。'),source='研究预算、请求时限、结构化输出及检查点管理实现')
    core()
    closing()


def core():
    page(5,'入库时先区分副本和版本','改名后的同一文件可以直接复用；内容相近的两版论文却可能报告不同实验。系统把重复检测与删除决定分开。',
        Strip(('30 篇','单批导入上限'),('100 MB','单个科研 PDF 上限'),('1 000 页','科研导入页数上限')),
        para('科研助手还限制每份材料最多提取 200 万字符。单篇理解图另有更小的生成限制。长教材可以先入库，再通过目录选择章节阅读，不能据此认定可一次生成全书理解图。'),
        table(['情况','识别方法','用户如何处理'],[
        ['完全相同','计算文件字节哈希，文件名不参与相同副本判定。','复用已有记录，避免重复入库。'],
        ['疑似同稿','优先比较 arXiv 编号；缺少编号时比较前几个文本块的词项集合。','仅在同编号、版本号明确且最新版本唯一时建议保留新版。也可以全部保留。'],
        ['对照两版','合并空白后按文本块对齐，统计新增、删除、修改与位置变化。','查看两侧页码和差异摘录。图片和版式不参与比较，OCR 错字可能形成假差异。']],[.205,.385,.41]),
        note('删除保护','原始 PDF 与库内副本分开存放。用户确认后若修订号已改变，需刷新后重新选择；正在处理的论文受任务保护。'),source='论文库、版本分组及文本差异比较实现')
    page(5,'把文本导航和原页版面分开','读者查找章节时需要可搜索的文字，检查分式或表格时却要看到原来的位置。工作台保留两种视图，不改写 PDF 原件。',
        sub('从章节跳到参考文献，再回到引文'),
        para('优先读取书签，缺少书签时从正文标题构建目录。章节能对齐时高亮标题，否则只定位到页。方括号编号与文末条目唯一对应时才建立链接，返回时恢复原文位置。'),
        table(['版面对象','本机按页处理','需要人工确认'],[
        ['双栏与跨栏','按词框聚合成行，寻找分栏位置，再组织阅读顺序。','跨栏标题、脚注或不规则栏宽可能打乱顺序。'],
        ['表格与插图','提取表格单元格、图片区域，依据位置关联图注，必要时提示未还原。','无框表格、合并单元格及相邻多图可能配错。'],
        ['公式','结合数学符号和字形位置生成公式区域与候选表达式，可对照原图。','上下标、分数线与符号映射可能错误，候选式并非数学证明。'],
        ['扫描页','渲染稀疏图像页后调用系统 OCR，记录识别结果与缺口。','识别出文字并不意味着能从整页扫描图恢复表格和公式结构。']],[.205,.415,.38]),
        para('公式可根据字形生成 LaTeX 候选。源码还提供可选的本地 pix2tex 转写，须另备配置与权重，默认不启用。引擎缺失或超时会给出提示，仍可查看原页。'),
        note('定位边界','选中文字来自应用的正文栏，不是浏览器内置 PDF 画布。此处说明的是公式候选生成机制，不代表已验证专业识别引擎的准确率。'),source='目录导航、单页版面分析、字形转换和 Windows OCR 实现')
    page(5,'选段翻译与双栏阅读','选中一段英文并不会自动发出请求。用户点“翻译”“AI 解释”或提交问题后，才把任务所需的文字交给当前模型。',
        flow(('划选原文','同一页正文'),('核对选区','修订与偏移'),('按需处理','翻译或追问'),('定位引句','回到选区')),
        sub('保留原句，也保留它所在的位置'),
        para('后端用论文标识、修订号、页码和 UTF-16 偏移核对文本。针对同一选区的追问，在预算内最多附带最近三轮记录。选区、模型或论文修订改变时，另起对话。'),
        table(['阅读方式','实现与异常处理'],[['中英双栏','打开当前页先查看缓存，点击翻译或补译后才处理缺失段。按段落双向同步滚动，可关闭同步；窄屏改为上下排列。'],['术语和数值','本机术语库参与翻译。术语变化后不直接沿用旧结果。点“需复核”返回原段检查数字和单位。'],['整篇翻译','按原文标识对齐，能确认归属的多段译文可合并。无法对齐时，仅对当前批次逐段恢复，额外调用计入预算。']],[.24,.76]),
        note('公式与代码','对可识别的代码和带分隔符的公式先放置标记，译后再还原。保护标记丢失时拒绝该结果；缺少分隔符的表达式仍要人工检查。'),source='选区校验、并排阅读、术语管理和翻译对齐实现')
    page(5,'核验一句话需要两次检查','第一步查“这句话在不在这篇论文里”，第二步查“这段原文能不能支持当前结论”。前者可以逐字匹配，后者还需要判断实验语境。',
        sub('先判证据方向，再查高风险措辞'),
        table(['判定','适用情况','研究者下一步'],[
        ['引句支持','当前材料给出与陈述相符的引句。','检查数据集、模型规模、基线和指标是否全部匹配。'],
        ['存在相反证据','材料中的结论或数据与陈述方向不同。','并列查看冲突片段，先排除实验设置不同造成的表面冲突。'],
        ['证据不足','没有找到足以作出判断的原文。','扩大页码、补充论文或缩小主张，不把缺证写成反例。']],[.23,.345,.425]),
        para('成果复核可重新对照当前库内的页码、文本块和原句。规则另查数值、单位、数据集标号、否定词、显著性以及因果措辞，把可疑位置交给读者。'),
        sub('示例：得分变化不等于显著提升'),
        para('假设原表仅列出两个分数，草稿却写“显著优于所有基线”。即使数字抄录无误，仍需查对是否做过显著性检验、比较集合是否完整。缺少这些信息时，只报告表中可比的差值。'),
        note('冲突处理','核验说明触发数值或措辞规则时，该组降为证据不足。不同组同时出现支持和反向证据时，汇总结果明确保留两种意见。'),source='学术事实核验、成果审计与本地引句复查实现；示例为假设情形')
    page(5,'多角色协作如何处理分歧','对“BERT 继承了原始 Transformer 的哪些部件”这样的跨篇问题，先拆解检索目标，再撰写和审查，避免只依据一篇摘要推断另一篇。',
        flow(('规划员','提出子问题'),('检索员','本机取证'),('分析员','附引句起草'),('审查员','接受或退回')),
        para('规划员提出一至三个互补问题。检索员在指定论文和页码内找证据，按论文、文本块和引句去重。分析员可提交带来源的草稿、请求补检，或报告证据不足。'),
        table(['审查结果','程序如何推进'],[['接受','本地审计没有待处理提醒且审查通过时，才将草稿作为结论。'],['修订','若审查要求修改，反馈会连同相关陈述交回分析员。本地规则有提醒时，即使模型同意也改为修订。'],['补检','检查新检索词并优先呈现新增证据，避免重复问题挤占轮次。'],['停止','没有可靠命中、缺少新方向或轮次用尽时，保留过程和停止原因，不把未通过的草稿作为最终结论。']],[.21,.79]),
        Strip(('3 轮','分析与审查上限'),('7 步','最多模型步骤，不计重试'),('1 个模型','不同角色分别请求')),
        note('独立性的限度','角色分开请求有助于定位错误，但共享模型仍可能重复同一偏差。审查通过不等于外部同行评议。'),source='协作研究的规划、局部检索、证据分析和独立审查实现')
    page(5,'从参考文献扩展到局部图谱','组会选读一批论文时，先看哪些工作互相引用，再决定补读什么。图谱的范围始终是当前选择的论文集合。',
        sub('从库内显式引用建立有向边'),
        para('程序从参考文献段落识别论文标识或题名，保留来源页、文本块和引句。从引用方指向被引方的边可回查原文。旧图谱是快照，匹配规则更新后需重新生成。'),
        table(['观察角度','能解释什么','不能据此推断什么'],[
        ['入度与出度','所选集合内被其他论文引用及引用其他论文的情况。','零入度可能来自集合不完整或解析遗漏。'],
        ['PageRank','在选定网络内，哪些节点更值得优先回读。','局部排序不能代替全领域引用统计或学术质量评价。'],
        ['有向介数','哪些节点经常处在有向最短路径上。','处于中间位置不等于对后续工作构成因果影响。']],[.22,.39,.39]),
        sub('继续找论文时区分两种依据'),
        para('用户先在本机预览参考文献，再确认向 Crossref 或 arXiv 查询公开书目。只有核验命中且有 arXiv 条目的结果才能再次确认下载。书目不唯一或来源矛盾时，保留歧义提示。'),
        para('科研雷达按日或按周查询订阅主题。应用运行时才自动刷新，失败则保留上次简报。在本机用 TF-IDF 余弦相似度、反馈与代码链接等信号排序。推荐理由不代表已证实引用或成功复现。'),source='显式引用匹配、网络指标、参考文献核验与科研雷达实现')
    page(5,'把阅读记录整理成研究材料','论文精读、多篇综述和双语阅读由固定步骤组成。每个已完成阶段可单独查看；后续失败时，前面的成果不必重做。',
        table(['输出','如何形成','使用限制'],[
        ['单篇理解图','把问题、方法、实验与局限组织成有出处的节点及关系。','沿节点或连线回查引句，人工修正后再用作讲解材料。'],
        ['跨篇综述','保留来源差异，按问题整理多篇对比和综述，再形成写作框架。','实验条件不一致时分别列出，不能直接比较名次。'],
        ['未来方向','结合论文时间、局限与可用的新工作线索，提出待验证的问题。','归为研究建议，不声称已经排除所有已有研究。'],
        ['图表与图注','从 CSV 读取数值列，按类别或次序绘制柱状图或折线图。','图注描述图示范围；全表统计与绘图抽取范围分别注明。']],[.21,.395,.395]),
        sub('导出后还能复查什么'),
        para('成果可导出为分页 PDF 或带原生段落、表格的可编辑 Word 文档。引用快照保留当时使用的原句。方法架构中的绘图代码作为文本交付，程序不会自行执行模型生成的脚本。'),
        note('图表口径','当前制图模块最多选取五个数值列，图中最多展示前 30 行，统计使用全表有效值。缺失项留空，不能把空值当成零。'),source='单篇理解图、多篇研究、工作流编排、数据图表和文档导出实现')


def closing():
    page(6,'技术创新与应用创新','关键设计是让研究者能在生成前调整取证范围、在生成后检查支持关系，并在任务中断后保留已验证的工作。',
        sub('技术创新点'),
        table(['设计','解决的问题与做法'],[['检索结果可检查','把本地混合排序与证据预览连接起来。对跨篇问题分配候选，保留弱匹配提示，避免把高分误读成强证据。'],['引句与语义分查','程序先核对来源，再结合陈述核验和数值规则发现语义风险。协作审查不能绕过已有的本地风险提示。'],['断点与额度绑定','把内容、模型、任务规则写入指纹。重启续跑保留已用额度，避免换论文后误用旧译文或重复执行完成阶段。']],[.26,.74]),
        sub('应用创新点'),
        para('外文精读时，读者可以从一个术语开始，查看选段翻译，再打开双栏核对整段。遇到小数点或单位疑点时回到相应原文，最后对照原页表格，而不必把问题和引文分别复制到多个工具。'),
        para('组会准备时，读者先用局部图谱选出需要回读的论文，再对照方法和实验条件。若一项主张没有依据，协作记录可以直接转为下一轮补读清单，避免在综述中留下无来源的判断。'),
        source='阅读工作区、证据检索、协作核验与可恢复工作流的组合设计')
    page(7,'历史测量：内部引用匹配量','历史第一轮测量从赛题目录排除扫描副本和长教材，保留 25 篇普通论文，共 930 页。前后比较使用同一组文献。',
        Bars(),
        para('调整后共匹配 91 条，其中题名匹配 57 条、标识匹配 34 条。历史检查覆盖页码、文本块与引句，并补回了从 BERT 到 Transformer 的一条漏引。'),
        note('如何解读','36 条增至 91 条是匹配量增加，不是准确率。没有逐条人工标注的完整引用集合，不能据此计算精确率或召回率。'),
        sub('历史检查还说明了什么'),
        table(['检查对象','历史记录','证据边界'],[
        ['单篇问答','标准文本版 Transformer 的五道示例题都召回了相关原文。','只说明找到了候选证据，未验证最终生成的回答。'],
        ['跨篇比较','BERT 对照样本合计选出八段，覆盖了首页以外的正文。','候选分布改变，不能据此判断解释是否正确。'],
        ['可靠性','第一轮去重后 175 项后端检查通过，另记录四项质量专项。','限于该轮次。各组不累加，不当作本轮回归结果。']],[.21,.4,.39]),source='项目交接记录第 4 节，第一轮：可靠性与真实论文检索')
    page(7,'扫描件：找到一次还不够','历史第二轮对 Transformer 的扫描副本进行识别。必须分开统计有文字输出的页面、至少找到一次的目标，以及全部预期出现位置。',
        Strip(('15/15','有识别输出的页'),('5/5','至少命中一次的目标'),('6/10','命中的预期位置')),
        para('五个目标是 Aidan、P100、0.98、28.4 和 Jimmy Lei Ba。按目标种类计，至少命中一次的数量由 2/5 增至 5/5。但 P100 只命中四处中的两处，28.4 只命中三处中的一处。'),
        note('实际影响','能查到一个数值，不表示表格中的其他同值位置也已识别。核对设备、分数或公式时，应回到原页并检查对应表头。'),
        sub('同轮导航测试与已知缺口'),
        table(['样本','历史观察'],[['标准文本版','识别 24 个目录项和 36 条编号文献；多头注意力小节定位到第 4 页标题，编号 [1] 可找到第 10 页条目。'],['长教材','541 页教材识别出 181 个目录项。目录可用不代表全书内容已经逐段验证。'],['隔离界面','三页样本能从引用处跳到文末再返回，并恢复焦点。缺失的编号不生成链接。'],['环境限制','当时只有中文 OCR 包，英文识别器候选选择仅做模拟检查。该结果不能外推到其他语言包和扫描质量。']],[.24,.76]),source='项目交接记录第 4 节，第二轮：阅读导航与 OCR')
    page(7,'部署与分层测试','推荐先在独立的 Windows 环境验证本地阅读，再打开模型能力。工作区源码、历史可执行文件和公网演示属于不同交付对象。',
        sub('桌面源码运行路径'),
        para('准备 Python 3.12、WebView2 和所需的 Windows OCR 语言包。在项目根目录使用独立虚拟环境，按顺序运行下列命令。修改前端模块后需要重新嵌入。'),
        table(['顺序','在已激活的隔离环境中运行'],[['安装依赖','python -m pip install -r requirements-desktop.txt'],['检查依赖','python -m pip check'],['嵌入界面','python scripts/embed_ui_vendor.py'],['启动应用','python assistant_web.py']],[.235,.765]),
        para('远程服务通过环境变量 LLM_BASE_URL、LLM_MODEL 和 LLM_API_KEY 配置。密钥不得写入公开仓库。使用本地 1.5B 模型时需另备受信服务程序与权重，并检查回环服务可用性。'),
        sub('建议按三层验证'),
        para('先在隔离目录用模拟接口检查超时、取消和断点；再用界面回归检查选段、双栏、跳转和导出；最后用授权模型与标注样本逐条评估答案、翻译和引用。测试目录与真实论文库分开。'),
        note('演示范围','独立浏览器演示使用六篇虚构短文，在本页检索和统计，不调用桌面端或模型。旧版程序不会随源码自动更新；公网可用性与新包仍需另验。'),source='桌面依赖清单、环境变量配置、隔离演示说明与科研阅读验证说明')
    page(8,'总结与展望','科研小助手把阅读、检索和写作连接到同一份原文上。研究者可以回查引用、辨认缺失证据，在任务中断后沿用经过检查的阶段。',
        sub('下一轮应优先验证哪些问题'),
        table(['待验证问题','建议方法','单独报告的指标'],[
        ['检索是否更好','固定文献和查询，标注证据位置，比较纯词项、混合召回和加入重排后的结果。','前 K 条召回率、弱匹配比例及检索耗时。'],
        ['答案是否有据','让复核者逐条标记引句与主张的支持关系，单列缺证和相反证据。','引句定位成功率、主张支持率和错误接受率。'],
        ['版面是否可靠','对同一篇的文字版与扫描版分别标注栏序、单元格、公式和数字出现位置。','逐位置命中、单元格错位和公式符号错误。'],
        ['续跑是否节省','固定输入与模型，注入断流和缓存损坏，比较续跑与重做。','重复请求数、总用时、实际费用和完成阶段一致性。']],[.235,.42,.345]),
        para('版本比较还应补齐赛题指定的真实 v7 与 v1 配对，按先导入新版、再导入旧版的顺序复测。相似样本和模拟接口不能代替这项检查。'),
        note('使用原则','材料不足时保留疑问，原文冲突时列出条件。把关键判断留给研究者，让每项结论都有明确的核查路径。'),source='赛题测试数据要求、历史测量局限及后续评测设计')


def render():
    content()
    total=len(pages)+1
    assert total==20
    cover=STAGE/'cover.pdf'; body=STAGE/'body.pdf'
    render_cover('01',{'kicker':'技术方案   /   RESEARCH ASSISTANT','hero':project,
                 'summary':'从论文原句出发，找到支撑结论的证据。<br/>在同一处翻译选段、比较论文、核验引用。',
                 'meta':'Windows 桌面应用<br/>文献阅读、分析与科研写作'},str(cover),
                 palette={'primary':violet,'text':ink,'muted':muted,'bg':'#ffffff'},fonts={'sans':'UniSong'})
    c=canvas.Canvas(str(body),pagesize=A4,initialFontName='UniSong')
    errors=[];metrics=[];links=[]
    for n,(ch,title,lead,parts,source) in enumerate(pages,2):
        label(c,M,H-44,'%02d   /   %s'%(ch,sections[ch-1]),11,A,True)
        label(c,W-M,H-44,'科研小助手     技术方案',10,D,False,170,'right')
        size=min(32,CW/fm.stringWidth(title,'UniHei',1))
        label(c,M,H-101,title,size,B,True)
        blocks=[para(lead,14,23,A)]+list(parts)
        heights=[b.wrapOn(c,CW,H)[1] for b in blocks]
        gaps=[(8 if isinstance(a,Paragraph) and a.style.fontSize==18 else 22 if isinstance(a,Bars) or isinstance(b,Bars) else 12) for a,b in zip(blocks,blocks[1:])]
        room=H-127-87
        delta=(room-sum(heights)-sum(gaps))/len(gaps)
        metrics.append({'page':n,'block_heights':heights,'spare':round(delta*len(gaps),1)})
        if delta < -5:errors.append((n,round(delta,1),heights))
        gaps=[x+min(14,delta) for x in gaps]
        y=H-127
        for b,h,g in zip(blocks,heights,gaps+[0]):
            if n==2 and isinstance(b,Table) and len(b._rowHeights)==6:
                top=y-b._rowHeights[0]
                for rowheight,target in zip(b._rowHeights[1:],(2,4,9,16,20)):
                    links.append(((M,top-rowheight,W-M,top),target-1));top-=rowheight
            y-=h;b.drawOn(c,M,y);y-=g
        c.setLineWidth(.7);c.setStrokeColor(S);c.line(M,64,W-M,64)
        label(c,M,40,'依据：'+source,9.3,D,False,CW-65)
        label(c,W-M,39,f'{n:02d}  /  {total}',10,A,True,60,'right');c.showPage()
    c.save();(STAGE/'layout.json').write_text(json.dumps(metrics,indent=2),encoding='utf8')
    if errors:raise ValueError(errors)
    writer=PdfWriter();writer.append(str(cover));writer.append(str(body))
    from pypdf.annotations import Link
    assert len(links)==5
    for rect,target in links:
        writer.add_annotation(1,Link(rect=rect,target_page_index=target,border=[0,0,0]))
    last=0
    for index,(ch,title,*_) in enumerate(pages,1):
        if ch!=last:
            parent=writer.add_outline_item('%02d  %s'%(ch,sections[ch-1]),index);last=ch
        writer.add_outline_item(title,index,parent=parent)
    writer.add_metadata({'/Title':project+' | 技术方案','/Subject':'论文阅读、混合检索、证据核验与多角色研究协作','/Author':'科研小助手项目组','/Creator':'Research Assistant'})
    result=STAGE/'brief.pdf';writer.write(result)
    read=PdfReader(result);assert len(read.pages)==20
    children=[row for group in read.outline if isinstance(group,list) for row in group]
    assert [(d.title,read.get_destination_page_number(d)) for d in children]==[(row[1],i) for i,row in enumerate(pages,1)]
    texts=[p.extract_text() for p in read.pages];s='\n'.join(texts)
    assert all(t in s for t in sections+['选型理由','集成方式','优化策略','技术创新点','应用创新点','5/5','6/10','25 篇','36 条','91 条','不是准确率','多角色协作','选段翻译','双栏','版面','核验'])
    (STAGE/'text-check.txt').write_text(s,encoding='utf8');print('Staged',len(texts),result.stat().st_size)


def inspect():
    import pdfplumber,pikepdf
    p=STAGE/'brief.pdf';stats=[]
    with pikepdf.Pdf.open(p) as doc:
        assert not doc.check_pdf_syntax()
    with pdfplumber.open(p) as doc:
        assert len(doc.pages)==20
        for n,page in enumerate(doc.pages,1):
            chars=[ch for ch in page.chars if ch['text'].strip()]
            assert chars and not any(ch['text'] in ['\ufffd','\x00','□'] or ch['x0']<-.01 or ch['x1']>W+.1 or ch['top']<0 or ch['bottom']>H+.1 for ch in chars),n
            if n>1:
                assert all(M-.2<=ch['x0'] and ch['x1']<=W-M+.2 for ch in chars),n
                band={}
                for ch in chars:
                    for other in band.get(round(ch['top']),[]):
                        assert min(ch['x1'],other['x1'])-max(ch['x0'],other['x0'])<1.3,(n,ch['text'],other['text'])
                    band.setdefault(round(ch['top']),[]).append(ch)
            stats.append({'page':n,'characters':len(chars),'xmin':round(min(k['x0'] for k in chars),1),'xmax':round(max(k['x1'] for k in chars),1)})
            page.close()
    subprocess.run(['pdftoppm','-scale-to','1040','-png',str(p),str(STAGE/'page')],check=True)
    sheet=Image.new('RGB',(5*306,4*431),shade)
    for n in range(20):
        with Image.open(STAGE/f'page-{n+1:02}.png') as im:
            assert im.convert('L').getextrema()[0]<160
            im.thumbnail((296,421));sheet.paste(im,(n%5*306+5,n//5*431+5))
    sheet.save(STAGE/'review.png')
    digest=hashlib.sha256(p.read_bytes()).hexdigest()
    (STAGE/'validation.json').write_text(json.dumps({'sha256':digest,'bytes':p.stat().st_size,'pages':stats,'outside':0,'overlap_same_line':0},indent=2),encoding='utf8')
    print('Checked',len(stats),'pages;',sum(row['characters'] for row in stats),'characters;',digest)


if __name__=='__main__':
    if '--publish' in sys.argv:
        p=STAGE/'brief.pdf'; manifest=json.loads((STAGE/'validation.json').read_text(encoding='utf8'))
        assert hashlib.sha256(p.read_bytes()).hexdigest()==manifest['sha256']
        OUTPUT.parent.mkdir(parents=True,exist_ok=True)
        with OUTPUT.open('xb') as f:f.write(p.read_bytes())
        assert OUTPUT.read_bytes()==p.read_bytes();print(OUTPUT,OUTPUT.stat().st_size)
    elif '--inspect' in sys.argv:inspect()
    else:render()
