"""Native, offline PDF/DOCX rendering of validated research reports."""
from pathlib import Path
import re
from xml.sax.saxutils import escape
from .research_verification import verification_lines


def clean(text):
    return re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]','',str(text))


def render_citation_graph(graph, path):
    if len(graph['nodes'])>8:return render_large_citation_graph(graph,path)
    import math
    from PIL import Image, ImageDraw, ImageFont
    image=Image.new('RGB',(1200,850),'white');draw=ImageDraw.Draw(image)
    font=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',19)
    small=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',16)
    nodes=graph['nodes'];positions={}
    for i,node in enumerate(nodes):
        angle=-math.pi/2+2*math.pi*i/max(1,len(nodes))
        positions[node['id']]=(600+440*math.cos(angle),410+300*math.sin(angle))
    for edge in graph['edges']:
        a,b=positions[edge['source']],positions[edge['target']];dx,dy=b[0]-a[0],b[1]-a[1];distance=math.hypot(dx,dy)
        if not distance:continue
        ux,uy=dx/distance,dy/distance;offset=min(98/max(abs(ux),.001),38/max(abs(uy),.001))
        start=(a[0]+ux*offset,a[1]+uy*offset);end=(b[0]-ux*offset,b[1]-uy*offset)
        draw.line((start,end),fill='#8a9aab',width=3)
        draw.polygon([end,(end[0]-ux*15-uy*7,end[1]-uy*15+ux*7),(end[0]-ux*15+uy*7,end[1]-uy*15-ux*7)],fill='#6c8198')
    for node in nodes:
        x,y=positions[node['id']];draw.rounded_rectangle((x-98,y-38,x+98,y+38),radius=12,fill='#f3f5f8',outline='#778ba2',width=2)
        label=node['label'];lines=[label[i:i+12] for i in range(0,min(len(label),36),12)]
        if len(label)>36:lines[-1]+='…'
        for i,line in enumerate(lines):draw.text((x-88,y-28+i*22),line,font=font,fill='#202123')
    draw.text((28,20),'所选文献的显式引用关系',font=font,fill='#202123')
    draw.text((28,806),'箭头表示引用；未匹配不等于未引用，局部中心性不代表领域权威。',font=small,fill='#555555')
    Path(path).parent.mkdir(parents=True,exist_ok=True);image.save(path)


def render_large_citation_graph(graph,path):
    import math
    from PIL import Image,ImageDraw,ImageFont
    image=Image.new('RGB',(1800,1740),'white');draw=ImageDraw.Draw(image)
    font=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',32);heading=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',30)
    nodes=graph['nodes'];positions={};draw.text((35,22),f'{len(nodes)} 篇文献的局部引用网络（数字对应下方图例）',font=heading,fill='#202123')
    for i,node in enumerate(nodes):
        angle=-math.pi/2+2*math.pi*i/len(nodes);positions[node['id']]=(900+730*math.cos(angle),610+450*math.sin(angle))
    for edge in graph['edges']:
        a,b=positions[edge['source']],positions[edge['target']];dx,dy=b[0]-a[0],b[1]-a[1];distance=math.hypot(dx,dy) or 1;ux,uy=dx/distance,dy/distance
        start=(a[0]+ux*30,a[1]+uy*30);end=(b[0]-ux*33,b[1]-uy*33)
        draw.line((start,end),fill='#9aa8ba',width=3);draw.polygon([end,(end[0]-ux*16-uy*7,end[1]-uy*16+ux*7),(end[0]-ux*16+uy*7,end[1]-uy*16-ux*7)],fill='#79899e')
    for i,node in enumerate(nodes):
        x,y=positions[node['id']];fill='#c18335' if node.get('role')=='局部核心候选' else '#417ab7'
        draw.ellipse((x-28,y-28,x+28,y+28),fill=fill);draw.text((x-12,y-14),str(i+1),font=font,fill='white')
        col=i%2;row=i//2;label=node['label']
        draw.text((35+col*880,1110+row*36),f'{i+1}. '+label[:22]+('…' if len(label)>22 else ''),font=font,fill='#202123')
    draw.text((35,1685),'箭头：引用方 → 被引用方；局部核心不代表领域基石，完整指标与证据见正文。',font=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',26),fill='#555555')
    Path(path).parent.mkdir(parents=True,exist_ok=True);image.save(path);image.close()


def source_label(source):
    location=f"第 {source['page']} 页，段落 {source['block_id']}" if source.get('page') else '近期论文摘要'
    return f"[{source['ref']}] {source['title']}，{location}。"+((' '+source['url']) if source.get('url') else '')


def table_layout(data,total):
    references=not data.get('computed')
    columns=data['columns']+(['依据'] if references else [])
    rows=[r['cells']+([' '.join('['+ref+']' for ref in r['refs'])] if references else []) for r in data['rows']]
    weights=[3,.8,1.2,1.5,1.5,2] if data.get('computed') and len(columns)==6 else [1]*(len(columns)-1)+[1.4]
    return columns,rows,[total*w/sum(weights) for w in weights]


def export_docx(report, path, image_path=None):
    from docx import Document
    from docx.shared import Inches, Pt, RGBColor
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    doc=Document();section=doc.sections[0]
    section.page_width=Inches(8.5);section.page_height=Inches(11)
    section.top_margin=section.bottom_margin=section.left_margin=section.right_margin=Inches(1)
    for name,size in [('Normal',12),('Title',18),('Heading 1',15),('Heading 2',13)]:
        style=doc.styles[name];style.font.name='Times New Roman';style.font.size=Pt(size);style.font.color.rgb=RGBColor(0,0,0)
        style.element.get_or_add_rPr().get_or_add_rFonts().set(qn('w:eastAsia'),'宋体')
        style.paragraph_format.space_after=Pt(6);style.paragraph_format.line_spacing=1.1
    for border in doc.styles['Title'].element.xpath('./w:pPr/w:pBdr/w:bottom'):border.set(qn('w:val'),'nil')
    doc.core_properties.title=clean(report['title']);doc.core_properties.author='';doc.core_properties.subject='科研助手工作成果'
    doc.add_paragraph(clean(report['title']),style='Title')
    for note in report.get('scope',[]):doc.add_paragraph(clean(note))
    for note in verification_lines(report):doc.add_paragraph(clean(note))
    if image_path and Path(image_path).is_file():doc.add_picture(str(image_path),width=Inches(6.3))
    for part in report['sections']:
        doc.add_heading(clean(part['heading']),level=1)
        for item in part['paragraphs']:
            prefix='建议（待验证）：' if item.get('proposal') else ''
            refs=' '.join('['+r+']' for r in item['refs'])
            doc.add_paragraph(clean(prefix+item['text']+(' '+refs if refs else '')))
        if part.get('table'):
            data=part['table'];columns,values,widths=table_layout(data,6.5);table=doc.add_table(rows=1,cols=len(columns));table.style='Table Grid'
            table.autofit=False
            for cell,label,width in zip(table.rows[0].cells,columns,widths):
                cell.width=Inches(width);cell.text=clean(label)
                for run in cell.paragraphs[0].runs:run.bold=True
                shade=OxmlElement('w:shd');shade.set(qn('w:fill'),'F1F1F1');cell._tc.get_or_add_tcPr().append(shade)
            repeat=OxmlElement('w:tblHeader');table.rows[0]._tr.get_or_add_trPr().append(repeat)
            for item in values:
                for cell,value,width in zip(table.add_row().cells,item,widths):
                    cell.width=Inches(width);cell.text=clean(value)
                    for para in cell.paragraphs:
                        for run in para.runs:run.font.size=Pt(10)
        if part.get('code'):
            doc.add_paragraph('代码文本（未执行或编译）')
            for line in part['code'].splitlines():
                para=doc.add_paragraph();run=para.add_run(clean(line));run.font.name='Consolas';run.font.size=Pt(9)
    if report.get('citations'):
        doc.add_heading('原文证据',level=1)
        for source in report['citations']:
            doc.add_paragraph(clean(source_label(source)))
            doc.add_paragraph(clean(source['quote']))
    footer=section.footer.paragraphs[0];footer.alignment=1
    field=OxmlElement('w:fldSimple');field.set(qn('w:instr'),'PAGE');footer._p.append(field)
    doc.save(path)


def export_pdf(report, path, image_path=None):
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, LongTable, TableStyle, Image
    font='ResearchSong'
    if font not in pdfmetrics.getRegisteredFontNames():
        source=Path('C:/Windows/Fonts/simsun.ttc')
        if not source.is_file():raise ValueError('导出 PDF 需要 Windows 宋体字体 simsun.ttc')
        pdfmetrics.registerFont(TTFont(font,str(source),subfontIndex=0))
    body=ParagraphStyle('body',fontName=font,fontSize=11,leading=16,spaceAfter=7,wordWrap='CJK',splitLongWords=True,alignment=TA_LEFT)
    heading=ParagraphStyle('heading',parent=body,fontSize=14,leading=20,spaceBefore=12,spaceAfter=7,keepWithNext=True)
    title=ParagraphStyle('title',parent=body,fontSize=18,leading=25,spaceAfter=16,keepWithNext=True)
    small=ParagraphStyle('small',parent=body,fontSize=9,leading=13)
    def para(value,style=body):return Paragraph(escape(clean(value)).replace('\n','<br/>'),style)
    content=[para(report['title'],title)]
    content.extend(para(note,small) for note in report.get('scope',[]))
    content.extend(para(note,small) for note in verification_lines(report))
    if image_path and Path(image_path).is_file():
        from PIL import Image as PILImage
        with PILImage.open(image_path) as im:width,height=im.size
        max_height=560 if len(report.get('citation_graph',{}).get('nodes',[]))>8 else 340
        factor=min(468/width,max_height/height);content.append(Image(str(image_path),width=width*factor,height=height*factor))
    for part in report['sections']:
        content.append(para(part['heading'],heading))
        for item in part['paragraphs']:
            prefix='建议（待验证）：' if item.get('proposal') else ''
            refs=' '.join('['+r+']' for r in item['refs']);content.append(para(prefix+item['text']+(' '+refs if refs else '')))
        if part.get('table'):
            data=part['table'];columns,values,widths=table_layout(data,468)
            rows=[[para(c,small) for c in columns]]
            rows.extend([para(c,small) for c in item] for item in values)
            table=LongTable(rows,colWidths=widths,repeatRows=1,hAlign='LEFT',splitInRow=1)
            table.setStyle(TableStyle([('GRID',(0,0),(-1,-1),.4,colors.HexColor('#D9D9D9')),('BACKGROUND',(0,0),(-1,0),colors.HexColor('#F1F1F1')),('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),5),('RIGHTPADDING',(0,0),(-1,-1),5)]))
            content.extend([table,Spacer(1,10)])
        if part.get('code'):
            content.append(para('代码文本（未执行或编译）',small))
            content.extend(para(line or ' ',small) for line in part['code'].splitlines())
    if report.get('citations'):
        content.append(para('原文证据',heading))
        for source in report['citations']:
            content.append(para(source_label(source),small))
            content.append(para(source['quote'],small))
    def page_number(canvas,doc):
        canvas.setFont(font,9);canvas.drawCentredString(letter[0]/2,35,str(doc.page))
    SimpleDocTemplate(str(path),pagesize=letter,leftMargin=72,rightMargin=72,topMargin=65,bottomMargin=55,title=clean(report['title']),author='').build(content,onFirstPage=page_number,onLaterPages=page_number)
