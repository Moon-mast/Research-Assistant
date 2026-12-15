/* Only saved, explicitly enabled topics are refreshed by the desktop scheduler. */
window.createRadar = function ({call,submit,open,toast}) {
  const panel=document.createElement('details');
  panel.id='researchRadar';panel.className='research-summary-card';
  panel.innerHTML=`<summary>科研雷达 · 个性化简报</summary>
    <p class="sub">仅向 arXiv 发送公开主题，每次检查最新 10 条，在本机按论文库、反馈和开源线索排序。更换主题会重置简报。应用关闭时不运行。</p>
    <div class="research-actions"><input class="gx-in" maxlength="160" aria-label="雷达主题" placeholder="公开主题，例如 machine translation">
    <select class="gx-in" aria-label="雷达频率"><option value="7">每周</option><option value="1">每天</option></select>
    <label><input type="checkbox">自动联网刷新</label><button>保存订阅</button><button>立即检查</button><button>查看本机简报</button></div>
    <p class="sub" role="status"></p><div style="max-height:40vh;overflow:auto"></div>`;
  document.querySelector('[data-research-pane="discovery"]').prepend(panel);
  const [topic,enabled]=panel.querySelectorAll('input'),frequency=panel.querySelector('select');
  const [save,check,view]=panel.querySelectorAll('button'),status=panel.querySelector('[role=status]');
  let saved='',dirty=false,sequence=0;
  const date=seconds=>new Date(seconds*1000).toLocaleString();
  function render(r){
    const d=r.digest;
    saved=d.topic||'';
    if(!dirty){topic.value=saved;enabled.checked=!!d.enabled;frequency.value=String(d.days||7);}
    check.disabled=!saved||r.refreshing;
    status.textContent=(r.refreshing?'正在检索… ':d.error||'')+(d.updated?`上次成功 ${date(d.updated)} · 最近新增 ${d.new_count} 篇`:'尚无简报')+
      (d.enabled?` · 下次检查 ${date(d.due)}`:' · 自动刷新已关闭');
    const feed=panel.lastElementChild;feed.replaceChildren();
    for(const item of d.items||[]){
      const card=document.createElement('article'),title=document.createElement('button');
      title.className='research-report-entry';title.textContent=item.title;
      title.onclick=()=>open('https://arxiv.org/abs/'+item.id);
      const why=document.createElement('p');why.className='sub';why.textContent=item.published+' · '+item.why+(item.code_urls.length?' · 有代码链接线索':'');
      card.append(title,why);feed.append(card);
    }
  }
  async function load(){
    const id=++sequence;
    try{const r=await call('research_radar',[]);if(id===sequence)render(r);}catch(e){toast(e.message);}
  }
  panel.ontoggle=()=>{if(panel.open)load();};
  panel.oninput=()=>{dirty=true;};
  view.onclick=load;
  save.onclick=async()=>{
    save.disabled=true;sequence++;
    try{
      const r=await call('research_radar_save',[topic.value,Number(frequency.value),enabled.checked]);
      dirty=false;render(r);toast('已保存科研雷达设置');
    }catch(e){toast(e.message);}finally{save.disabled=false;}
  };
  check.onclick=()=>{
    if(dirty||topic.value.trim()!==saved)return toast('请先保存当前主题和频率');
    submit('research_radar_refresh',[],'立即检索公开主题？','仅向 arXiv 发送主题：'+saved);
  };
  return {load};
};
