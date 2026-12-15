/* Read-only page geometry. All crops come from the app's own rendered page. */
window.createLayoutReader = function (options) {
  'use strict';
  const {make,button,host}=options;
  const dialog=make('dialog');dialog.id='layoutInspector';dialog.setAttribute('aria-label','本机版面解析');
  document.getElementById('maskPapers').append(dialog);
  const names={formula:'公式',table:'表格',image:'图片',caption:'图表标题'};
  function close(){
    if(dialog.open)dialog.close();
    dialog.replaceChildren();
  }
  function open(data){
    close();
    const head=make('div','','paper-toolbar'),title=make('strong','第 '+data.page+' 页 · 版面解析');
    const lines=button('layoutOrder','阅读顺序 · '+data.columns+' 栏',showOrder);
    head.append(title,lines,button('layoutClose','返回正文',close));
    const note=make('div','本机解析 · 文字、上下标、合并单元格与图注配对可能有误，请对照原页。'+data.notes.join(' '),'read-notice');
    const spread=make('div','','layout-spread');
    const left=make('div','','layout-preview'),right=make('div','','layout-right');
    const sheet=make('div','','layout-sheet'),img=make('img');
    img.alt='第 '+data.page+' 页原图';img.src=data.preview;
    const nav=make('div','','paper-toolbar layout-regions'),details=make('div','','layout-details');
    right.append(nav,details);sheet.append(img);left.append(sheet);spread.append(left,right);dialog.append(head,note,spread);
    function copy(value,latex=false){
      const b=button(latex?'layoutCopyLatex':'layoutCopy',latex?'复制 LaTeX':'复制文字',async()=>{
        try{await navigator.clipboard.writeText(value);b.textContent='已复制';}
        catch{host.toast('剪贴板不可用，请选中内容复制');}
      });
      return b;
    }
    function mark(index){
      dialog.querySelectorAll('[data-region]').forEach(b=>b.setAttribute('aria-pressed',String(Number(b.dataset.region)===index)));
      lines.setAttribute('aria-pressed',String(index===-1));
    }
    function showOrder(){
      mark(-1);details.replaceChildren();
      const text=data.lines.map(row=>row.text).join('\n');
      details.append(make('h3','按版面推断的阅读顺序'));
      if(!text){details.append(make('p','本页没有可用文字层。请对照原图和已提取的 OCR 正文。'));return;}
      details.append(copy(text));
      let section;
      for(const row of data.lines){
        if(section!==row.column){
          section=row.column;details.append(make('h4',section));
        }
        details.append(make('div',row.text,'layout-line'));
      }
      details.scrollTop=0;
    }
    async function focus(i){
      mark(i);details.replaceChildren();
      const region=data.regions[i],box=region.bbox;
      details.append(make('h3',names[region.kind]+' · '+region.method));
      const canvas=make('canvas');
      canvas.setAttribute('aria-label','原始区域裁图');
      details.append(canvas);
      if(region.caption)details.append(make('p',region.caption));
      if(region.kind==='formula'){
        const ocr=region.latexSource==='pix2tex',glyph=region.latexSource==='glyph';
        if((ocr||glyph)&&region.latex){
          details.append(make('strong','LaTeX 候选 · '+(ocr?'本机 pix2tex 公式 OCR':'字形推断（非专业 OCR）')));
          // Keep untrusted math as selectable literal text, never HTML or executable TeX.
          const code=make('code',region.latex,'layout-latex');
          Object.assign(code.style,{display:'block',whiteSpace:'pre-wrap',padding:'9px',background:'var(--side)'});
          details.append(code,copy(region.latex,true));
        }else details.append(make('strong','公式不可识别 · 请对照原图'));
        details.append(make('p',[region.ocrNote,'请核对符号、上下标和分式范围。'].filter(Boolean).join(' ')));
        if(region.text)details.append(make('strong','原始字形（含位置推断）'));
      }
      if(region.kind==='table'){
        const grid=make('table');
        for(const row of region.cells){
          const tr=make('tr');
          for(const value of row)tr.append(make('td',value));
          grid.append(tr);
        }
        const scroll=make('div','','layout-table');scroll.append(grid);details.append(scroll);
      }else if(region.text)details.append(make('pre',region.text));
      const extra=(region.fractions||[]).map(f=>'分式候选  ('+f.numerator+') / ('+f.denominator+')');
      for(const fraction of extra)details.append(make('p',fraction,'layout-fraction'));
      if(region.text||region.caption)details.append(copy([region.text,...extra,region.caption].filter(Boolean).join('\n')));
      details.scrollTop=0;
      try{
        await img.decode();
        if(!canvas.isConnected)return;
        const sx=img.naturalWidth/data.width, sy=img.naturalHeight/data.height;
        canvas.width=Math.max(1,Math.round((box[2]-box[0])*sx));
        canvas.height=Math.max(1,Math.round((box[3]-box[1])*sy));
        canvas.getContext('2d').drawImage(img,box[0]*sx,box[1]*sy,canvas.width,canvas.height,0,0,canvas.width,canvas.height);
      }catch{if(canvas.isConnected)canvas.replaceWith(make('p','区域裁图不可用，请查看原 PDF。'));}
    }
    const counts={};
    data.regions.forEach((r,i)=>{
      const label=names[r.kind]+' '+(counts[r.kind]=(counts[r.kind]||0)+1);
      const region=button('',label,()=>focus(i)),overlay=button('','',()=>focus(i));
      region.dataset.region=overlay.dataset.region=i;
      region.dataset.kind=r.kind;
      overlay.className='layout-overlay';overlay.title=label;
      overlay.setAttribute('aria-label','定位'+label);
      const [x,y,x1,y1]=r.bbox;
      Object.assign(overlay.style,{left:100*x/data.width+'%',top:100*y/data.height+'%',
        width:100*(x1-x)/data.width+'%',height:100*(y1-y)/data.height+'%'});
      sheet.append(overlay);nav.append(region);
    });
    dialog.showModal();
    if(data.regions.length)focus(0);else showOrder();
  }
  return {open,close};
};
