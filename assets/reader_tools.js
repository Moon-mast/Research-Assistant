/* Reading tools share the existing paper job owner, including polling and cancellation. */
window.createReaderTools = function (host, show) {
  'use strict';
  const $ = id => document.getElementById(id);
  const body = $('paperBody'), shell = $('maskPapers'), main = body.closest('.read-main');
  const bar = $('paperNext').parentElement;
  const make = (tag, label, cls) => {
    const el = document.createElement(tag);
    if (label) el.textContent = label;
    if (cls) el.className = cls;
    return el;
  };
  function button(id, label, onClick) {
    const el = make('button',label);
    if (id) el.id = id;
    el.type = 'button'; el.onclick = onClick;
    return el;
  }

  let paper, info = {}, page, blocks, text, selected, parent = '', pending, busy = false;
  let generation = 0, activeRange;
  const panel = make('section', '', 'read-assist');
  panel.id='readAssist'; panel.hidden=true; panel.setAttribute('aria-label','选段助手');
  const commands = make('div','','paper-toolbar');
  const language = make('select','','gx-in');
  language.id = 'readLanguage'; language.setAttribute('aria-label','翻译目标语言');
  language.append(new Option('译成中文','中文'),new Option('译成英文','English'));
  const translate=button('readTranslate','翻译',()=>start('translate'));
  const explain=button('readExplain','AI 解释',()=>start('explain'));
  const ask=button('readAsk','提问',()=>start('ask'));
  const close=button('readDismiss','收起',dismiss);
  const origin=button('readOrigin','定位选段',locate);
  const notice=make('div','','read-notice'), prompt=make('input','','gx-in');
  prompt.id='readPrompt'; prompt.maxLength=1000; prompt.placeholder='只围绕此选段提问…';
  prompt.setAttribute('aria-label','选段问题');
  prompt.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing){e.preventDefault();start('ask');}};
  const log = make('div','','read-log'), status=make('div','','read-notice');
  log.id='readLog';log.setAttribute('aria-live','polite');status.setAttribute('role','status');
  const questionRow=make('div','','paper-toolbar read-question');
  commands.append(language,translate,explain,origin,close);
  questionRow.append(prompt,ask);
  panel.append(notice,commands,log,questionRow,status);
  main.append(panel);
  const history=make('section','','read-history');
  history.hidden=true; history.id='readHistoryList';
  bar.after(history);
  const historyButton=button('readHistory','阅读记录',openHistory);
  bar.append(historyButton);
  const layout = window.createLayoutReader({make,button,host});
  const inspect=button('readLayout','解析版面',()=>{
    if(!paper||busy)return;
    host.submit('paper_layout',[paper.id,paper.revision,page],false,{op:'layout',generation,page});
  });
  inspect.title='只在本机提取当前页的公式、表格、图片和阅读顺序';
  bar.append(inspect);
  const actions=[translate,explain,ask,language];
  const parallel = window.createParallelReader({host,button,make,body,bar,dismiss,
    info:()=>info,termsChanged:revision=>{
      if(info.glossary===revision)return;
      info.glossary=revision;
      info.checkpoints=(info.checkpoints||[]).filter(c=>!['translate','parallel'].includes(c.operation));
      showCheckpointCount();
    },
    selected:()=>selected?.text||''});

  function lock(value) {
    busy = value;
    inspect.disabled=value;
    parallel.lock(value);
    actions.forEach(b=>b.disabled=value);
    for (const b of history.querySelectorAll('[data-submit]')) b.disabled=value;
  }
  function infoChanged(value) {
    if (info.token && info.token!==value?.token) dismiss();
    info = value||{};
    if(info.warning)host.toast(info.warning);
    parallel.refreshInfo();
    showCheckpointCount();
  }
  function showCheckpointCount(){
    const count=(info.checkpoints||[]).length;
    historyButton.textContent='阅读记录'+(count?' · '+count+' 个断点':'');
  }
  function dismiss() {
    generation++; selected=null;activeRange=null; parent='';panel.hidden=true;history.hidden=true;
    history.replaceChildren();log.replaceChildren();status.textContent='';prompt.value='';
    ask.textContent='提问';prompt.placeholder='只围绕此选段提问…';
    if(window.CSS?.highlights) CSS.highlights.delete('reader-source');
  }
  function revealRange(){
    const range=activeRange;
    if(!range||!selected||panel.hidden)return;
    requestAnimationFrame(()=>{
      if(activeRange!==range||!body.contains(range.startContainer))return;
      const box=body.getBoundingClientRect(),rect=range.getBoundingClientRect();
      if(box.height>0 && (rect.top<box.top+2||rect.bottom>box.bottom-2))
        body.scrollTop+=rect.top-box.top-12;
    });
  }
  function reset(record, value) {
    layout.close();
    dismiss();parallel.reset();paper=record;infoChanged(value);pending=null;blocks=[];text='';
  }
  function changePage(record, number, rows, source, render) {
    layout.close();
    dismiss();paper=record;page=number;blocks=rows;text=source;
    parallel.page(record,number,render);
  }
  function activate(anchor) {
    if(selected && selected.start===anchor.start && selected.end===anchor.end && anchor.page===page) return;
    dismiss();selected=anchor;
    notice.textContent='第 '+page+' 页 · '+anchor.block_ids.join('、')+' · '+Array.from(anchor.text).length+' 字 · '+
      (info.ready?(info.local?'本机 ':'发送至 ')+info.model+' · 点击才发送选段和问题，追问最多带最近 3 轮。':
        '尚未配置模型。请先到设置中的“模型接入”完成配置。');
    panel.hidden=false;
  }
  function selectRange() {
    if (!paper||!shell.classList.contains('reading')||!shell.classList.contains('open')) return;
    const s=window.getSelection();
    if(!s || !s.rangeCount || s.isCollapsed) {
      if (body.contains(s?.anchorNode) && !panel.contains(document.activeElement)) dismiss();
      return;
    }
    const r=s.getRangeAt(0);
    if (!body.contains(r.startContainer)||!body.contains(r.endContainer)) {
      if(!panel.contains(r.startContainer)||!panel.contains(r.endContainer)) dismiss();
      return;
    }
    const prefix=document.createRange();
    prefix.selectNodeContents(body);prefix.setEnd(r.startContainer,r.startOffset);
    const start=prefix.toString().length, value=r.toString(), end=start+value.length;
    if (!value.trim() || value!==text.slice(start,end)) {dismiss();return;}
    if (value.length>6000) {dismiss();host.toast('请将选段缩短至 6000 个字符以内');return;}
    const ids=[];
    let pos=0;
    for (const b of blocks) {
      if(pos<end && pos+b.text.length>start) ids.push(b.id);
      pos+=b.text.length;
    }
    activate({paper_id:paper.id,revision:paper.revision,page,start,end,text:value,block_ids:ids});
    activeRange=r.cloneRange();
    if(window.CSS?.highlights) CSS.highlights.set('reader-source',new Highlight(activeRange));
    revealRange();
  }
  let dragging=false;
  body.addEventListener('pointerdown',()=>{dragging=true;});
  document.addEventListener('pointerup',()=>{if(dragging){dragging=false;selectRange();}});
  document.addEventListener('pointercancel',()=>{dragging=false;});
  document.addEventListener('selectionchange',()=>{if(!dragging)selectRange();});
  panel.addEventListener('keydown',e=>{if(e.key==='Escape'){dismiss();body.focus();}});
  function locate() {
    if(!selected)return;
    const walker=document.createTreeWalker(body,NodeFilter.SHOW_TEXT);
    let node, pos=0;
    const range=document.createRange();
    while((node=walker.nextNode())) {
      const stop=pos+node.length;
      if(pos<=selected.start && selected.start<stop)range.setStart(node,selected.start-pos);
      if(pos<selected.end && selected.end<=stop){range.setEnd(node,selected.end-pos);break;}
      pos=stop;
    }
    body.focus({preventScroll:true});
    const s=window.getSelection();s.removeAllRanges();s.addRange(range);
    body.scrollTop+=range.getBoundingClientRect().top-body.getBoundingClientRect().top-18;
  }
  function start(op) {
    if(busy||!selected)return;
    if(!info.ready){status.textContent='尚未配置模型，选段未发送。';return;}
    const question=op==='ask'?prompt.value.trim():'';
    if(op==='ask'&&!question){prompt.focus();status.textContent='请输入问题';return;}
    status.textContent='正在处理当前选段，可用上方“取消任务”中止。';
    host.submit('paper_read',[paper.id,selected,op,language.value,question,op==='ask'?parent:'',info.token,info.glossary],
                false,{generation,op,question});
  }
  function error(message, request) {
    if(request?.op==='parallel'){parallel.error(message);return;}
    if(request?.generation===generation) status.textContent=message;
  }
  function append(result) {
    const card=make('article','','read-turn');
    const label=result.operation==='translate'?'译文 · '+result.language:result.operation==='explain'?'AI 解释':'问 · '+result.question;
    const header=make('div','','read-label');
    const copy=button('','复制',async()=>{
      try{await navigator.clipboard.writeText(result.answer);copy.textContent='已复制';}
      catch{host.toast('剪贴板不可用，请选中结果复制');}
    });
    header.append(make('strong',label),copy);
    card.append(header,make('p',result.answer));
    if(result.issues?.length)card.append(make('div','需复核 · '+result.issues.join('；'),'paper-warning'));
    const source=make('details');
    source.append(make('summary','第 '+result.anchor.page+' 页 · '+result.anchor.block_ids.join('、')+
      (result.insufficient?' · 查看选段':' · 核对原文')),make('p',result.quote||result.anchor.text));
    card.append(source);
    if(result.operation!=='translate'){
      parent=result.id; ask.textContent='追问';prompt.placeholder='继续追问这个选段…';
    }
    log.append(card);
    log.scrollTop=card.offsetTop;
    revealRange();
  }
  function finish(j) {
    const request=pending;pending=null;
    if(request?.op==='layout'||j.action==='layout'){
      if(j.status!=='completed')return j.status==='cancelled'?'版面解析已取消':'版面解析失败 · '+j.error;
      const r=j.result;
      if(request?.generation!==generation||request.id!==j.id||r.paper_id!==paper?.id||r.revision!==paper?.revision||
         r.page!==page||!shell.classList.contains('open')||!shell.classList.contains('reading'))return '版面解析完成 · 已离开原页';
      layout.open(r);
      return '本机版面解析完成'+(j.cache_hits?' · 已使用缓存':'');
    }
    const msg=j.status==='completed'?'阅读任务完成':j.status==='cancelled'?'已取消阅读任务':'阅读失败 · '+j.error;
    if (request?.op==='parallel'){
      parallel.complete(request);
      return msg;
    }
    if (!request||request.generation!==generation||j.id!==request.id) return msg+' · 当前选区已变化';
    if(j.status!=='completed'){status.textContent=msg;return msg;}
    const result=j.result, a=result.anchor;
    if(!selected||a.paper_id!==paper.id||a.revision!==paper.revision||a.page!==page||
       a.start!==selected.start||a.end!==selected.end||a.text!==selected.text) return msg+' · 当前选区已变化';
    append(result);
    if(prompt.value.trim()===request.question)prompt.value='';
    status.textContent=result.model+' · '+(result.cached?'复用 '+result.cached+' 段缓存 · ':'')+(result.context_turns?'带入 '+result.context_turns+' 轮 · ':'')+'请对照原文核实。';
    return msg;
  }
  function go(anchor) {
    if(!paper||anchor.revision!==paper.revision||anchor.paper_id!==paper.id)return false;
    show(anchor.page);
    if(text.slice(anchor.start,anchor.end)!==anchor.text)return false;
    activate(anchor);locate();return true;
  }
  async function openHistory() {
    if(!history.hidden){history.hidden=true;return;}
    if(!paper)return;
    dismiss();
    const epoch=generation;
    history.hidden=false;
    const clear=button('readClear','清除本篇阅读记录',async()=>{
      if(busy||!await host.confirm('清除本篇阅读记录？','将清除本篇的选段问答、翻译和版面缓存及阅读断点。论文、图谱、术语库和科研报告保留。')||epoch!==generation)return;
      try{
        await host.call('paper_clear_reading',[paper.id,paper.revision]);
        if(epoch===generation){infoChanged({...info,checkpoints:[]});dismiss();parallel.load();host.toast('已清除本篇阅读记录');}
      }catch(e){host.toast(e.message);}
    });
    clear.dataset.submit='1';clear.disabled=busy;
    history.append(clear);
    for(const cp of info.checkpoints||[]){
      const resume=button('','继续 · '+cp.label+' · '+cp.done+'/'+cp.total+' · 已用 '+cp.used+' 次 · '+(cp.question||cp.anchor.text?.slice(0,56)||cp.language),()=>{
        if(!busy&&cp.operation==='parallel'){
          show(cp.anchor.page);parallel.resume(cp);return;
        }
        if(busy||!go(cp.anchor))return;
        language.value=cp.language;prompt.value=cp.question;parent=cp.parent;
        status.textContent='正在继续断点…';
        host.submit('research_resume',[cp.id,false],false,{generation,op:cp.operation,question:cp.question});
      });
      resume.dataset.submit='1';resume.disabled=busy;history.append(resume);
    }
    try{
      const r=await host.call('paper_read_history',[paper.id,paper.revision]);
      if(epoch!==generation)return;
      if(!r.turns.length)history.append(make('p','当前模型和论文修订下暂无保存的选段问答。'));
      const turns=new Map(r.turns.map(t=>[t.id,t]));
      for(const t of r.turns.reverse()){
        history.append(button('','第 '+t.anchor.page+' 页 · '+t.question.slice(0,48)+' · '+t.anchor.text.slice(0,48),()=>{
          if(!go(t.anchor))return;
          let turn=t,chain=[];
          while(turn&&chain.length<32){chain.unshift(turn);turn=turns.get(turn.parent);}
          chain.forEach(append);
        }));
      }
    }catch(e){if(epoch===generation)history.append(make('p',e.message));}
  }
  return {reset,page:changePage,info:infoChanged,revisionInfo:()=>({...info,checkpoints:[]}),lock,dismiss,error,finish,pending:()=>!!pending,
    track(id,request){pending={id,...request};}};
};
