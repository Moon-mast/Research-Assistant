/* Page-scoped translation. Navigation only asks the local store for segment geometry and hits. */
window.createParallelReader = function (options) {
  'use strict';
  const {host,button,make,body,bar,dismiss,info,termsChanged,selected}=options;
  const shell=document.getElementById('maskPapers');
  let paper,page,render,plan,busy=false,enabled=false,version=0,rendered=false,termsEpoch=0;
  const pair=make('div','','read-pair'),target=make('div','','paper-source-text');
  target.id='readTranslated';target.hidden=true;target.tabIndex=0;target.setAttribute('aria-label','译文栏');
  body.before(pair);pair.append(body,target);
  const toggle=button('readParallel','双栏阅读',()=>mode(!enabled));
  toggle.setAttribute('aria-pressed','false');
  const glossaryButton=button('readTerms','术语库',toggleTerms);
  bar.append(toggle,glossaryButton);
  const toolbar=make('div','','paper-toolbar read-parallel-controls');
  toolbar.hidden=true;
  const language=make('select','','gx-in');
  language.id='readTarget';language.setAttribute('aria-label','双栏目标语言');
  language.append(new Option('原文 → 中文','中文'),new Option('原文 → 英文','English'));
  language.onchange=()=>{dismiss();load();};
  const run=button('readTranslatePage','翻译本页',()=>{
    if(busy||!plan||!plan.requests)return;
    host.submit('paper_read',[paper.id,plan.anchor,'parallel',language.value,'','',plan.connection,plan.glossary],
      false,{op:'parallel',page,language:language.value});
  });
  const sync=make('input');sync.type='checkbox';sync.checked=true;sync.id='readSync';
  const label=make('label');label.append(sync,document.createTextNode(' 同步滚动'));
  const notice=make('span','','read-notice');
  notice.id='readCache';notice.setAttribute('role','status');
  let flagged=[],next=0;
  const review=button('readReviewNext','定位疑点',()=>{
    if(!flagged.length)return;
    const i=flagged[next%flagged.length];next++;
    const row=target.children[i];
    if(!row)return;
    expected.delete(target);expected.delete(body);
    target.scrollTop=row.offsetTop;
    body.scrollTop=body.children[i].offsetTop;
    expected.set(body,body.scrollTop);expected.set(target,target.scrollTop);
    row.focus({preventScroll:true});
    review.textContent='定位疑点 '+((next-1)%flagged.length+1)+'/'+flagged.length;
  });
  review.hidden=true;
  function clearIssues(){flagged=[];next=0;review.hidden=true;}
  toolbar.append(language,run,label,notice,review);
  pair.before(toolbar);

  const expected=new WeakMap();
  function syncFrom(from,to) {
    if(!enabled||!sync.checked||!rendered)return;
    const top=from.scrollTop;
    // Ignore only the event for our own last write. A different scroll is user input.
    if(Math.abs((expected.get(from)??-100)-top)<1){expected.delete(from);return;}
    expected.delete(from);
    const a=from.children,b=to.children;
    if(!a.length||a.length!==b.length)return;
    let dest=0;
    if(top>0 && top+from.clientHeight>=from.scrollHeight-1) dest=to.scrollHeight-to.clientHeight;
    else if(top>0){
      let left=0,right=a.length-1;
      while(left<right){
        const mid=Math.ceil((left+right)/2);
        if(a[mid].offsetTop<=top+1)left=mid;else right=mid-1;
      }
      const ratio=(top-a[left].offsetTop)/Math.max(1,a[left].offsetHeight);
      dest=b[left].offsetTop+ratio*b[left].offsetHeight;
    }
    dest=Math.max(0,Math.min(dest,to.scrollHeight-to.clientHeight));
    if(Math.abs(dest-to.scrollTop)<.75)return;
    to.scrollTop=dest;expected.set(to,to.scrollTop);
  }
  body.addEventListener('scroll',()=>syncFrom(body,target),{passive:true});
  target.addEventListener('scroll',()=>syncFrom(target,body),{passive:true});
  function align(){expected.delete(body);syncFrom(body,target);}
  sync.onchange=align;
  if(window.ResizeObserver)new ResizeObserver(align).observe(pair);
  function lock(value) {
    busy=value;
    run.disabled=busy||!plan?.requests||!info().ready;
    language.disabled=busy;
    for(const el of editor.querySelectorAll('button[data-save]'))el.disabled=busy;
  }
  function mode(value) {
    dismiss();enabled=value;version++;plan=null;
    toggle.setAttribute('aria-pressed',String(value));
    toggle.textContent=value?'返回单栏':'双栏阅读';
    shell.classList.toggle('parallel',value);
    toolbar.hidden=target.hidden=!value;
    if(value)load();
    else if(rendered){
      const top=body.scrollTop;
      rendered=false;render();body.scrollTop=top;target.replaceChildren();
    }
  }
  function error(message) {notice.textContent=message;}
  function refreshInfo(){
    if(enabled && plan && (plan.glossary!==info().glossary||plan.connection!==info().token))load();
  }
  async function load(){
    if(!enabled||!paper)return;
    const epoch=++version;
    clearIssues();
    plan=null;lock(busy);notice.textContent='正在读取本地译文…';
    target.replaceChildren();
    try {
      const data=await host.call('paper_parallel',[paper.id,paper.revision,page,language.value]);
      if(epoch!==version)return;
      if(data.connection!==info().token)throw Error('模型已切换，请重新打开论文');
      termsChanged(data.glossary);
      if(!rendered){render(data.parts);rendered=true;}
      plan=data;
      let hits=0;
      for (const part of data.parts){
        const missing=part.answer===null;
        const node=make('div',missing?'尚未翻译':part.answer,'read-segment'+(missing?' missing':''));
        node.dataset.start=part.start;
        if(part.issues?.length){
          flagged.push(target.children.length);
          node.tabIndex=-1;
          node.append(make('div','需复核 · '+part.issues.join('；'),'paper-warning read-verification'));
        }
        if(!missing)hits++;
        target.append(node);
      }
      const count=data.parts.length;
      if(flagged.length){
        review.hidden=false;
        review.textContent=flagged.length+' 段需复核 · 定位';
      }
      const cost=info().ready?'仅将本页缺失段发给 '+info().model+'，预计 '+data.requests+' 次请求（不含重试）':
        '尚未配置模型，请在设置中完成模型接入';
      notice.textContent=count?'缓存 '+hits+'/'+count+' 段 · '+(data.requests?cost:'本地读取'):'本页没有可翻译正文';
      run.textContent=hits>0&&data.requests?'补译本页':'翻译本页';
      lock(busy);align();
    } catch(e) {if(epoch===version)error(e.message);}
  }
  function changePage(record,number,draw){
    version++;paper=record;page=number;render=draw;
    plan=null;rendered=false;
    target.replaceChildren();
    if(enabled)load();
  }
  function resume(cp){
    language.value=cp.language;mode(true);
    host.submit('research_resume',[cp.id,false],false,{op:'parallel',page,language:cp.language});
  }
  function complete(request){
    if(request.page===page && request.language===language.value)load();
  }

  const editor=make('section','','read-history read-glossary');
  editor.id='readGlossary';editor.hidden=true;toolbar.before(editor);
  async function toggleTerms(){
    const token=++termsEpoch;
    if(!editor.hidden){editor.hidden=true;return;}
    const initial=selected().trim();
    dismiss();
    editor.hidden=false;editor.textContent='正在读取本机术语库…';
    try{
      const data=await host.call('paper_glossary',[]);
      if(token!==termsEpoch)return;
      edit(data,initial.length<=100?initial:'');
    }catch(e){if(token===termsEpoch)editor.textContent=e.message;}
  }
  function edit(data,initial=''){
    termsChanged(data.revision);
    editor.replaceChildren();
    const inputs=make('div','','paper-toolbar'),en=make('input','','gx-in'),zh=make('input','','gx-in');
    en.id='readTermEn';zh.id='readTermZh';en.placeholder='英文术语';zh.placeholder='中文译名';
    for(const el of [en,zh]){el.maxLength=100;el.setAttribute('aria-label',el.placeholder);}
    if(/[\u4e00-\u9fff]/.test(initial))zh.value=initial;else en.value=initial;
    const message=make('div','本机术语库 · 双向匹配，优先长词。保存后旧译文将不再复用。','read-notice');
    let idx=-1,saving=false;
    async function save(rows) {
      if(busy||saving)return;
      saving=true;
      const token=termsEpoch;
      try{
        const saved=await host.call('paper_glossary',[rows,data.revision]);
        if(token!==termsEpoch)return;
        edit(saved);load();
      }catch(e){if(token===termsEpoch)message.textContent=e.message;}
      finally{saving=false;}
    }
    const add=button('readTermSave','添加术语',()=>{
      const next=data.terms.slice();
      next[idx<0?next.length:idx]={en:en.value.trim(),zh:zh.value.trim()};
      save(next);
    });
    add.dataset.save='1';
    inputs.append(en,zh,add,button('readTermsDone','完成',toggleTerms));
    editor.append(inputs,message);
    data.terms.forEach((t,i)=>{
      const row=make('div','','read-term');
      const change=button('','编辑',()=>{idx=i;en.value=t.en;zh.value=t.zh;add.textContent='保存修改';en.focus();});
      const remove=button('','移除',async()=>{
        if(!busy && await host.confirm('移除术语？',t.en+' → '+t.zh))await save(data.terms.filter((_,j)=>j!==i));
      });
      remove.dataset.save='1';
      row.append(make('span',t.en+' → '+t.zh),change,remove);editor.append(row);
    });
    lock(busy);
  }
  function reset(){
    clearIssues();
    termsEpoch++;version++;editor.hidden=true;editor.replaceChildren();enabled=false;rendered=false;paper=null;
    shell.classList.remove('parallel');toggle.setAttribute('aria-pressed','false');toggle.textContent='双栏阅读';
    target.hidden=toolbar.hidden=true;target.replaceChildren();plan=null;
  }
  return {lock,reset,page:changePage,load,resume,complete,error,refreshInfo};
};
