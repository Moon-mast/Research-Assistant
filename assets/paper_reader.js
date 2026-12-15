/* Offline text companion to the original PDF. Render one page, not the whole book. */
window.createPaperReader = function (goPdf, host) {
  'use strict';
  const byId = id => document.getElementById(id);
  const toggle = byId('paperReadMode'), shell = byId('maskPapers');
  const toc = byId('paperOutline'), body = byId('paperBody'), back = byId('paperBack');
  const input = byId('paperTextPage'), drawer = byId('paperContents');
  const pages = new Map(), anchors = new Map(), history = [];
  let paper, nav, page = 1, active, currentHeading;
  const tools = window.createReaderTools(host, show);

  function mode(enabled) {
    if (!enabled) tools.dismiss();
    shell.classList.toggle('reading', enabled);
    toggle.setAttribute('aria-pressed', String(enabled));
    toggle.textContent = enabled ? '返回理解图' : '目录与正文';
    byId('paperReading').hidden = !enabled;
  }
  toggle.onclick = () => {
    const enabled = !shell.classList.contains('reading');
    mode(enabled);
    if (enabled && Number(byId('paperPage').value) !== page) show(Number(byId('paperPage').value));
  };

  function outline() {
    const stack = [{level:0, list:toc}];
    nav.headings.forEach((h,i) => {
      while (stack.length > 1 && stack[stack.length-1].level >= h.level) stack.pop();
      const row = document.createElement('div'), button = document.createElement('button');
      button.className = 'read-heading';
      button.textContent = h.title;
      const num = document.createElement('small');
      num.textContent = h.page;
      button.append(num);
      button.onclick = () => {
        show(h.page,h.offset,true,h);
        if (window.innerWidth <= 700) drawer.open = false;
      };
      anchors.set(h,button);
      stack[stack.length-1].list.append(row);
      const next = nav.headings[i+1];
      if (next && next.level > h.level) {
        const group = document.createElement('div'), expand = document.createElement('button');
        group.className = 'read-group';
        expand.className = 'read-expand';
        const fold = closed => {
          group.hidden = closed;
          expand.textContent = closed ? '▸' : '▾';
          expand.setAttribute('aria-expanded',String(!closed));
          expand.setAttribute('aria-label',(closed?'展开 ':'折叠 ')+h.title);
        };
        expand.onclick = () => fold(!group.hidden);
        fold(nav.headings.length > 80 && i > 0);
        row.append(expand,button,group);
        stack.push({level:h.level, list:group});
      } else row.append(button);
    });
    if (!nav.headings.length) toc.textContent = '未识别到可靠标题，可按页阅读。';
  }

  function appendText(text, start, target) {
    const region = nav.regions[page];
    let cursor = 0;
    for (const match of text.matchAll(/\[\s*\d{1,4}(?:\s*[,，;；]\s*\d{1,4})*\s*\]/g)) {
      const at = start + match.index;
      if (region && at >= region[0] && at < region[1]) continue;
      const single = /^\[\s*(\d+)\s*\]$/.exec(match[0]);
      const tokens = single ? [match] : match[0].matchAll(/\d{1,4}/g);
      for (const token of tokens) {
        const number = single ? single[1] : token[0];
        const dest = nav.references[number];
        if (!dest) continue;
        const pos = single ? match.index : match.index + token.index;
        target.append(text.slice(cursor,pos));
        const cite = document.createElement('button');
        cite.className = 'read-cite';
        cite.dataset.offset = start + pos;
        // DOM text must stay byte-for-byte aligned with the original concatenated page.
        cite.textContent = token[0];
        if (single) cite.setAttribute('aria-label','['+number+']');
        cite.title = '查看参考文献 ['+number+'] · 第 '+dest.page+' 页';
        cite.onclick = () => {
          history.push({page, scroll:body.scrollTop, offset:start+pos, heading:currentHeading});
          if (history.length > 50) history.shift();
          show(dest.page,dest.offset);
        };
        target.append(cite);
        cursor = pos + token[0].length;
      }
    }
    target.append(text.slice(cursor));
  }

  function show(value, offset, sync=true, heading=null) {
    if (!paper) return;
    page = Math.max(1,Math.min(paper.pages, Math.trunc(value)||1));
    input.value = page;
    if (sync) goPdf(page);
    byId('paperPrev').disabled = page===1;
    byId('paperNext').disabled = page===paper.pages;
    back.disabled = !history.length;
    const blocks = pages.get(page)||[];
    const text = blocks.map(b => b.text).join('');
    byId('paperTextHint').textContent = !text ? '此页没有可读文字，请查看原 PDF。' :
      blocks.some(b=>b.text_source==='ocr') ? 'OCR 文字 · 划选可翻译和提问，数字与人名请对照原页。' : '划选正文可翻译、解释或追问 · 点击下划线编号查看文献';
    function render(parts) {
      body.replaceChildren();
      let mark;
      for (const part of (parts||[{start:0,end:text.length}])) {
        const {start,end}=part;
        const node=parts?document.createElement('div'):body;
        if(parts){node.className='read-segment';node.dataset.start=start;body.append(node);}
        if (Number.isInteger(offset) && offset >= start && offset < end) {
          appendText(text.slice(start,offset),start,node);
          const newline = text.indexOf('\n',offset);
          const stop = newline === -1 ? end : Math.min(end,newline);
          mark = document.createElement('mark');
          appendText(text.slice(offset,stop),offset,mark);
          node.append(mark);
          appendText(text.slice(stop,end),stop,node);
        } else appendText(text.slice(start,end),start,node);
      }
      body.scrollTop = mark ? Math.max(0,mark.offsetTop - 14) : 0;
    }
    render();
    tools.page(paper,page,blocks,text,render);
    if (active) active.removeAttribute('aria-current');
    const current = heading || nav.headings.filter(h=>h.page<page || (h.page===page && h.offset<=(offset??0))).pop();
    currentHeading = heading;
    active = anchors.get(current);
    if (active) active.setAttribute('aria-current','location');
  }
  back.onclick = () => {
    const prior = history.pop();
    if (!prior) return;
    show(prior.page, prior.heading?.offset, true, prior.heading);
    const source = body.querySelector('[data-offset="'+prior.offset+'"]');
    if (source) source.focus({preventScroll:true});
    body.scrollTop = prior.scroll;
  };
  byId('paperPrev').onclick = () => show(page-1);
  byId('paperNext').onclick = () => show(page+1);
  byId('paperTextGo').onclick = () => show(Number(input.value));
  input.onkeydown = e => {if(e.key==='Enter') show(Number(input.value));};
  function reset(record, index, info) {
    paper = record;
    tools.reset(record,info);
    mode(false);
    toggle.disabled = !record;
    history.length = 0;
    anchors.clear(); pages.clear(); toc.replaceChildren(); body.replaceChildren();
    active = null; nav = null;
    if (!record) return;
    nav = index || {headings:[],references:{},regions:{},source:'正文'};
    for (const b of paper.blocks) {
      if (!pages.has(b.page)) pages.set(b.page,[]);
      pages.get(b.page).push(b);
    }
    drawer.open = window.innerWidth>700;
    byId('paperOutlineInfo').textContent = nav.source+' · '+nav.headings.length+' 节';
    input.max = paper.pages;
    byId('paperPageCount').textContent = '/ '+paper.pages;
    outline(); show(1,undefined,false);
  }
  function revise(record){
    if(record&&paper?.id===record.id&&paper.revision!==record.revision){
      reset(record,nav,tools.revisionInfo());
    }
  }
  return {reset, show, tools, revise, close:()=>mode(false)};
};
