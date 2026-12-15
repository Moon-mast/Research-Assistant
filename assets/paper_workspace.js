/* Source for the offline paper workbench; embedded by scripts/embed_ui_vendor.py. */
// Shared by the paper and research panels. Only status reads are retried.
window.createWorkspaceJobs=function(prefix,call,onProgress,onFinish,onResume){
 'use strict';
 var status=document.getElementById(prefix+'Status'),cancel=document.getElementById(prefix+'Cancel');
 var reconnect=document.createElement('button'),box=document.createElement('div'),active=null,timer,locked=false;
 reconnect.id=prefix+'Reconnect';reconnect.type='button';reconnect.textContent='手动重连';reconnect.hidden=true;cancel.after(reconnect);
 box.id=prefix+'Checkpoints';box.hidden=true;box.style.maxHeight='18vh';box.style.overflow='auto';status.after(box);
 function checkpoints(items){
  box.replaceChildren();
  (items||[]).forEach(function(item){
   var row=document.createElement('div'),label=document.createElement('span');
   row.className=prefix==='paper'?'paper-toolbar':'research-actions';row.dataset.checkpointId=item.id;
   var state={failed:'失败',cancelled:'已取消',interrupted:'已中断'}[item.status]||'未完成';
   label.className='sub';label.style.overflowWrap='anywhere';
   label.textContent=item.label+' · '+state+' · 已完成 '+item.done+'/'+item.total+' · 已用 '+item.used+' 次请求'+(item.error?' · '+item.error:'');
   row.appendChild(label);
   [false,true].forEach(function(restart){
    var button=document.createElement('button');button.type='button';button.textContent=restart?'重新开始':'继续';
    button.disabled=locked;button.onclick=function(){if(!active&&!locked)onResume(item,restart);};row.appendChild(button);
   });
   box.appendChild(row);
  });
  box.hidden=!!active||!box.childElementCount;
 }
 function lock(value){locked=value;box.querySelectorAll('button').forEach(function(b){b.disabled=value;});}
 function clear(){clearTimeout(timer);active=null;cancel.disabled=true;reconnect.hidden=true;checkpoints([]);}
 function watch(id){
  if(!id||active&&active.id===id)return;
  clear();active={id:id,failures:0,reading:false};cancel.disabled=false;status.textContent='任务已启动';timer=setTimeout(check,500);
 }
 function finish(j){clear();onFinish(j);}
 async function check(){
  var task=active;if(!task||task.reading)return;
  clearTimeout(timer);task.reading=true;reconnect.disabled=true;
  var j,deadline;
  try{
   var timeout=new Promise(function(_,reject){deadline=setTimeout(function(){reject(new Error('任务状态查询超时'));},15000);});
   var response=await Promise.race([call(prefix+'_job',[task.id]),timeout]);j=response.job;
   if(!j||!['running','cancelling','completed','cancelled','failed'].includes(j.status))throw new Error('任务状态无效');
  }catch(e){
   if(task!==active)return;
   if(/任务已失效/.test(e.message)){finish({status:'failed',error:e.message});return;}
   var seconds=Math.min(30,Math.pow(2,task.failures++));
   status.textContent='暂时无法查询任务状态，'+seconds+' 秒后自动重连，不会重复提交。';
   reconnect.hidden=false;timer=setTimeout(check,seconds*1000);return;
  }finally{clearTimeout(deadline);task.reading=false;if(task===active)reconnect.disabled=false;}
  if(task!==active)return;
  task.failures=0;reconnect.hidden=true;
  if(j.status!=='running'&&j.status!=='cancelling'){finish(j);return;}
  status.textContent=(j.status==='cancelling'?'正在取消，等待当前请求结束…':j.progress||'运行中')+(j.cache_hits?' · 缓存命中 '+j.cache_hits+' 次':'');
  timer=setTimeout(check,500);onProgress(j);
 }
 reconnect.onclick=check;
 cancel.onclick=function(){
  var task=active;if(!task)return;
  call(prefix+'_cancel',[task.id]).then(function(r){if(task===active){status.textContent=r.msg;check();}}).catch(function(e){if(task===active)status.textContent=e.message;});
 };
 return {watch:watch,clear:clear,checkpoints:checkpoints,lock:lock,get id(){return active&&active.id;}};
};
window.createPaperWorkspace=function(host){
 'use strict';
 var $=function(id){return document.getElementById(id);},paper=null,pdfUrl='',selection=null,epoch=0,loading=false,submitting=false,zoom=1;
 var kinds={question:'研究问题',method:'核心方法',module:'关键模块',formula:'公式',setup:'实验设置',result:'实验结果',conclusion:'结论',assumption:'前提假设',limitation:'局限'};
 var relations={proposes:'提出',contains:'包含',uses:'使用',evaluates:'验证',reports:'报告',supports:'支持',limits:'限制',assumes:'假设',compares:'对比'};
 var colors={question:'#3979bb',method:'#5c65ba',module:'#5c65ba',formula:'#5c65ba',setup:'#378573',result:'#378573',conclusion:'#a86d25',assumption:'#a86d25',limitation:'#b65c59'};
 function call(method,args){return host.rpc(method,args).then(function(r){if(!r||r.ok===false)throw new Error(r&&r.msg||'操作失败');return r;});}
 function report(error){host.toast(error.message||String(error));}
 function text(tag,content,className){var el=document.createElement(tag);el.textContent=content;if(className)el.className=className;return el;}
 function status(message){$('paperStatus').textContent=message;}
 function normalize(value){return String(value).normalize('NFKC').replace(/\s+/g,' ').trim();}
 function refreshList(id){return call('papers_list',[]).then(function(r){var select=$('paperLibrary');select.innerHTML='';select.appendChild(new Option(r.items.length?'选择论文':'尚未导入论文',''));r.items.forEach(function(row){select.appendChild(new Option(row.title+' · '+row.pages+' 页'+(row.has_graph?' · 已有图谱':''),row.id));});select.value=id||paper&&paper.id||'';});}
 function showPdfPage(page){
  $('paperPage').value=page;
  // Edge's embedded PDF viewer can ignore a fragment-only navigation while
  // the old document is loading. A page-specific URL starts the right view.
  var url=pdfUrl+'?readerPage='+page+'#page='+page+'&view=FitH';
  if($('paperPdf').getAttribute('src')!==url)$('paperPdf').src=url;
 }
 var reader=window.createPaperReader(showPdfPage,{call:call,submit:submit,confirm:host.confirm,toast:host.toast});
 var jobs=window.createWorkspaceJobs('paper',call,function(j){
  if(j.action==='question'&&j.answer)$('paperAnswer').textContent=j.answer;
 },finishJob,function(item,restart){
  // Existing graphs can only be replaced via the original, checkbox-protected generate action.
  if(restart&&paper.graph)submit('paper_generate',[paper.id],true);
  else submit('research_resume',[item.id,restart],restart);
 });
 function updateControls(){
  var busy=!!jobs.id||submitting||loading,protectedGraph=!!(paper&&paper.graph&&!$('paperReplace').checked);
  $('paperGenerate').disabled=!paper||busy||protectedGraph;
  $('paperAsk').disabled=!selection||busy;$('paperDeleteGraph').disabled=!paper||!paper.graph||busy;$('paperDelete').disabled=!paper||busy;
  $('paperReplace').disabled=busy;
  if($('paperEditSave'))$('paperEditSave').disabled=busy;
  jobs.lock(!paper||busy||protectedGraph);
  reader.tools.lock(busy);
 }
 async function openPaper(id,evidence){
  if(!id)return;
  var previousJob=jobs.id,request=++epoch;loading=true;submitting=false;jobs.clear();updateControls();status('正在读取论文…');
  try{
   var r=await call('paper_open',[id]);if(request!==epoch)return;
   previousJob=null;paper=r.paper;pdfUrl=r.pdf_url;selection=null;reader.reset(paper,r.navigation,r.reader);renderPaper(true);refreshList(id).catch(report);
   applyJobState(r);
   if(evidence)showEvidence(evidence);
  }catch(e){
   if(request!==epoch)return;
   if(previousJob)jobs.watch(previousJob);else status(e.message);
   $('paperLibrary').value=paper?paper.id:'';report(e);
  }
  finally{if(request===epoch){loading=false;updateControls();}}
 }
 function applyJobState(r){
  reader.tools.info(r.reader);
  if(r.job_id)jobs.watch(r.job_id);else jobs.checkpoints(r.checkpoint?[r.checkpoint]:[]);
 }
 // Refresh the checkpoint without losing the reader position, selection or failure message.
 async function refreshCurrent(reloadGraph){
  if(!paper||loading||submitting||jobs.id)return;
  var request=epoch;loading=true;updateControls();
  try{
   var r=await call('paper_open',reloadGraph?[paper.id]:[paper.id,paper.revision]);if(request!==epoch)return;
   if(r.unchanged){applyJobState(r);return;}
   if(reloadGraph||paper.revision!==r.paper.revision){
    if(paper.revision!==r.paper.revision)reader.reset(r.paper,r.navigation,r.reader);
    paper=r.paper;pdfUrl=r.pdf_url;selection=null;renderPaper(false);refreshList(paper.id).catch(report);
   }
   applyJobState(r);
  }catch(e){if(request===epoch)report(e);}
  finally{if(request===epoch){loading=false;updateControls();}}
 }
 function renderPaper(resetPdf){
  $('paperReplace').checked=false;updateControls();
  if(!paper){reader.reset(null);$('paperReplaceLabel').style.display='none';return;}
  $('paperReplaceLabel').style.display=paper.graph?'block':'none';$('paperTitle').textContent=paper.title;
  $('paperWarnings').textContent=((paper.ocr_pages||[]).length?' 已自动 OCR '+paper.ocr_pages.length+' 页，识别文字/公式可能有误，请核对原页。':'')+((paper.ocr_errors||[]).length?' OCR 失败页：'+paper.ocr_errors.map(function(e){return e.page+'（'+e.error+'）';}).join('；')+'。':'')+(paper.blank_pages.length?'第 '+paper.blank_pages.join('、')+' 页没有可提取文字，当前分析不覆盖这些页面。':'')+(paper.graph?' 已处理 '+paper.graph.chunks+' 个文本分块；'+paper.graph.rejected+' 条无效抽取已丢弃。引句位置已核对，关系含义仍需人工核验。':' 扫描页导入时自动本机 OCR。生成使用已配置的 API，最多 24 个分块。');
  $('paperPage').max=paper.pages;
  if(resetPdf){showPdfPage(1);$('paperEvidence').textContent='点击证据后在此高亮对应原文；PDF 跳转到相应页面。';}
  status(paper.graph?'图谱已保存 · '+paper.graph.nodes.length+' 个节点 / '+paper.graph.edges.length+' 条关系':'PDF 已导入，可直接进入“目录与正文”划选翻译和提问。');
  renderSummary();renderGraph();renderSelection();
  $('paperAnswer').textContent='';$('paperAnswerSources').innerHTML='';var last=(paper.questions||[]).slice(-1)[0];if(last&&paper.graph&&paper.graph.nodes.concat(paper.graph.edges).some(function(item){return item.id===last.item_id;}))showAnswer(last);
 }
 function evidenceButton(e,label){var button=text('button',label||('第 '+e.page+' 页 · '+e.quote.slice(0,55)), 'paper-evidence-link');button.onclick=function(){showEvidence(e);};return button;}
 function renderSummary(){var box=$('paperSummary');box.innerHTML='';if(paper.graph&&paper.graph.summary_stale)box.appendChild(text('p','论文内容或图谱已有变更；下方总结生成于变更前，请重新生成并核对。','paper-warning'));if(!paper.graph){box.appendChild(text('p','先生成总结与理解图。','sub'));return;}(paper.graph.summary||[]).forEach(function(item){var card=text('article','','paper-summary-card');card.appendChild(text('h4',item.section));card.appendChild(text('p',item.text));item.evidence.forEach(function(e){card.appendChild(evidenceButton(e));});box.appendChild(card);});}
 function showEvidence(e){
  reader.close();
  var block=e.block_id&&paper.blocks.find(function(b){return b.id===e.block_id;});
  var page=Number(e.page||block&&block.page),quote=normalize(e.quote||'');
  if(!Number.isInteger(page)||page<1||page>paper.pages){host.toast('无法定位引用页');return;}
  showPdfPage(page);
  // Older citation networks store only the page and quotation. Never match on another page.
  var source=block&&Number(block.page)===page?normalize(block.text):'';
  if(!source||quote&&!source.includes(quote)){
   block=null;source=normalize(paper.blocks.filter(function(b){return Number(b.page)===page;}).map(function(b){return b.text;}).join(' '));
  }
  var box=$('paperEvidence');box.innerHTML='';box.appendChild(text('b','第 '+page+' 页'+(block?' · '+block.id:'')));
  var at=quote?source.indexOf(quote):-1,p=text('p','','paper-source-text');
  if(at>=0){p.appendChild(document.createTextNode(source.slice(0,at)));p.appendChild(text('mark',source.slice(at,at+quote.length)));p.appendChild(document.createTextNode(source.slice(at+quote.length)));}
  else{box.appendChild(text('p','已定位原页，未能精确匹配引文，请核对 PDF。','paper-warning'));p.textContent=source;}
  box.appendChild(p);tab('evidence');setTimeout(function(){var mark=box.querySelector('mark');if(mark)mark.scrollIntoView({block:'nearest'});},0);
 }
 function tab(name){document.querySelectorAll('[data-paper-tab]').forEach(function(b){b.classList.toggle('active',b.dataset.paperTab===name);});document.querySelectorAll('[data-paper-pane]').forEach(function(el){el.hidden=el.dataset.paperPane!==name;});}
 function svg(tag,attrs,content){var el=document.createElementNS('http://www.w3.org/2000/svg',tag);Object.keys(attrs||{}).forEach(function(k){el.setAttribute(k,attrs[k]);});if(content!=null)el.textContent=content;return el;}
 function renderGraph(){
  var canvas=$('paperGraph');canvas.innerHTML='';if(!paper||!paper.graph){$('paperGraphCount').textContent='';canvas.appendChild(svg('text',{x:25,y:50,fill:'currentColor'},'导入论文并生成图谱后，在此探索论证结构。'));return;}
  var graph=paper.graph,query=$('paperFilter').value.trim().toLowerCase(),full=$('paperView').value==='all',nodes=[];
  var counts={};graph.nodes.forEach(function(n){var count=counts[n.kind]||0;counts[n.kind]=count+1;if(full||count<2)nodes.push(n);});
  if(query)nodes=graph.nodes.filter(function(n){return(n.label+' '+n.description).toLowerCase().includes(query);});
  if(selection&&selection.type==='node'&&!nodes.some(function(n){return n.id===selection.item.id;}))nodes.push(selection.item);
  var order=Object.keys(kinds);nodes.sort(function(a,b){return order.indexOf(a.kind)-order.indexOf(b.kind);});
  var positions={},height=Math.max(400,Math.ceil(nodes.length/3)*120+40),width=620;
  canvas.setAttribute('viewBox','0 0 '+width+' '+height);canvas.style.width=(width*zoom)+'px';canvas.style.height=(height*zoom)+'px';
  var defs=svg('defs'),marker=svg('marker',{id:'paperArrow',viewBox:'0 0 10 10',refX:9,refY:5,markerWidth:6,markerHeight:6,orient:'auto-start-reverse'});marker.appendChild(svg('path',{d:'M 0 0 L 10 5 L 0 10 z',fill:'#8d96a4'}));defs.appendChild(marker);canvas.appendChild(defs);
  nodes.forEach(function(n,i){positions[n.id]={x:12+(i%3)*205,y:25+Math.floor(i/3)*120};});
  graph.edges.forEach(function(e){var a=positions[e.source],b=positions[e.target];if(!a||!b)return;var active=selection&&(selection.item.id===e.id||(selection.type==='node'&&(e.source===selection.item.id||e.target===selection.item.id)));
   var horizontal=a.y===b.y,forward=b.x>a.x,x1=horizontal?a.x+(forward?188:0):a.x+94,y1=horizontal?a.y+38:a.y+76,x2=horizontal?b.x+(forward?0:188):b.x+94,y2=horizontal?b.y+38:b.y,curve=horizontal?('M '+x1+' '+y1+' C '+(x1+(forward?35:-35))+' '+y1+' '+(x2+(forward?-35:35))+' '+y2+' '+x2+' '+y2):('M '+x1+' '+y1+' C '+x1+' '+(y1+35)+' '+x2+' '+(y2-35)+' '+x2+' '+y2);
   var group=svg('g',{'data-paper-edge':e.id,tabindex:0,role:'button','aria-label':relations[e.relation]+'：'+e.description});
   group.appendChild(svg('path',{d:curve,stroke:'transparent','stroke-width':15,fill:'none'}));group.appendChild(svg('path',{d:curve,stroke:active?'#3979bb':'#8d96a4','stroke-width':active?2.5:1.3,opacity:active?1:.32,fill:'none','marker-end':'url(#paperArrow)','stroke-dasharray':e.level==='inferred'?'5 4':''}));
   if(active)group.appendChild(svg('text',{x:(x1+x2)/2+4,y:(y1+y2)/2,fill:'currentColor','font-size':11},relations[e.relation]));
   group.onclick=function(){select('edge',e);};group.onkeydown=function(event){if(event.key==='Enter')select('edge',e);};canvas.appendChild(group);
  });
  nodes.forEach(function(n){var p=positions[n.id],active=selection&&selection.type==='node'&&selection.item.id===n.id;
   var g=svg('g',{transform:'translate('+p.x+','+p.y+')',tabindex:0,role:'button','data-paper-node':n.id,'aria-label':n.label});
   g.appendChild(svg('rect',{width:188,height:76,rx:10,fill:'var(--paper-card)',stroke:active?'#3979bb':'var(--line)','stroke-width':active?2.5:1}));
   g.appendChild(svg('text',{x:12,y:20,'font-size':10,fill:colors[n.kind]},kinds[n.kind]+(n.verified?' · 已核验':'')));
   var chunks=Array.from(n.label),lines=[chunks.slice(0,12).join(''),chunks.slice(12,24).join('')+(chunks.length>24?'…':'')];
   lines.forEach(function(line,i){if(line)g.appendChild(svg('text',{x:12,y:42+i*18,'font-size':13,fill:'currentColor'},line));});
   g.onclick=function(){select('node',n);};g.onkeydown=function(event){if(event.key==='Enter')select('node',n);};canvas.appendChild(g);
  });
  $('paperGraphCount').textContent='当前显示 '+nodes.length+'/'+graph.nodes.length+' 个节点 · 虚线为跨段归纳';
 }
 function select(type,item){selection={type:type,item:item};renderGraph();renderSelection();tab('details');}
 function renderSelection(){
  reader.revise(paper);
  var box=$('paperSelection');box.innerHTML='';updateControls();
  if(!selection){box.appendChild(text('p','点击节点或连线，查看原文证据、关联内容并提问。','sub'));return;}
  var item=selection.item;box.appendChild(text('h4',selection.type==='node'?item.label:relations[item.relation]));box.appendChild(text('p',item.description||'暂无说明'));
  box.appendChild(text('small',(item.verified?'用户已核验':'AI 生成，待人工核验')+(selection.type==='edge'?' · '+(item.level==='inferred'?'跨段归纳':'原文明示（模型判断）'):'')));
  item.evidence.forEach(function(e){box.appendChild(evidenceButton(e));});
  if(selection.type==='node'){var links=paper.graph.edges.filter(function(e){return e.source===item.id||e.target===item.id;});if(links.length)box.appendChild(text('h4','关联关系'));links.forEach(function(e){var other=paper.graph.nodes.find(function(n){return n.id===(e.source===item.id?e.target:e.source);});var b=text('button',relations[e.relation]+' · '+(other?other.label:''),'paper-evidence-link');b.onclick=function(){select('edge',e);};box.appendChild(b);});}
  var edit=document.createElement('details');edit.appendChild(text('summary','纠正内容与人工核验'));var label=document.createElement(selection.type==='node'?'input':'select');label.id='paperEditLabel';label.className='gx-in';
  if(selection.type==='node'){label.value=item.label;label.maxLength=90;}else Object.keys(relations).forEach(function(key){label.appendChild(new Option(relations[key],key));});if(selection.type==='edge')label.value=item.relation;
  edit.appendChild(label);var description=document.createElement('textarea');description.id='paperEditDescription';description.className='gx-in';description.value=item.description;description.maxLength=1000;edit.appendChild(description);
  var checked=document.createElement('label'),check=document.createElement('input');check.type='checkbox';check.id='paperEditVerified';check.checked=!!item.verified;checked.appendChild(check);checked.appendChild(document.createTextNode(' 我已核对原文'));edit.appendChild(checked);
  var save=text('button','保存修正');save.id='paperEditSave';save.disabled=!!jobs.id||loading||submitting;save.onclick=function(){var request=epoch,values={description:description.value,verified:check.checked};values[selection.type==='node'?'label':'relation']=label.value;var id=item.id,type=selection.type;call('paper_update_item',[paper.id,type,id,values,paper.revision]).then(function(r){if(request!==epoch)return;$('paperReplace').checked=false;paper=r.paper;selection={type:type,item:paper.graph[type==='node'?'nodes':'edges'].find(function(n){return n.id===id;})};renderGraph();renderSelection();renderSummary();host.toast('修正已保存');}).catch(report);};edit.appendChild(save);box.appendChild(edit);
 }
 function showAnswer(result){$('paperAnswer').innerHTML=host.format(result.answer);var box=$('paperAnswerSources');box.innerHTML='';if(result.warning)box.appendChild(text('p',result.warning,'paper-warning'));(result.sources||[]).forEach(function(e){box.appendChild(evidenceButton(e,'['+e.ref+'] 第 '+e.page+' 页 · '+e.quote.slice(0,60)));});}
 async function submit(method,params,restart,reading){
  if(!paper||jobs.id||submitting||loading)return;
  var request=epoch,question=method==='paper_question';
  if(!reading&&!question&&paper.graph&&!$('paperReplace').checked)return;
  submitting=true;updateControls();
  try{
   if(restart&&!await host.confirm('重新开始生成理解图？','将放弃当前断点，从头生成，可能再次消耗模型请求。'+(paper.graph?'成功后会替换原图，包括人工修正。':'')))return;
   if(request!==epoch)return;
   var r=await call(method,params);if(request!==epoch)return;
   if(question){$('paperAnswer').textContent='';$('paperAnswerSources').innerHTML='';tab('question');}
   if(reading)reader.tools.track(r.job_id,reading);
   jobs.watch(r.job_id);
  }catch(e){
   if(request!==epoch)return;
   if(reading)reader.tools.error(e.message,reading);
   report(e);status(e.message);submitting=false;refreshCurrent(false);
  }finally{
   if(request===epoch){submitting=false;updateControls();}
  }
 }
 function finishJob(j){
  if(j.action==='reading'||j.action==='layout'||reader.tools.pending()){
   status(reader.tools.finish(j));refreshCurrent(false);return;
  }
  $('paperReplace').checked=false;
  if(j.status==='completed'&&j.action==='question'){
   showAnswer(j.result);status('回答已保存 · 引用位置可核查');
  }else if(j.status!=='completed')status(j.status==='cancelled'?'已取消，原图保留':'任务失败：'+j.error);
  refreshCurrent(j.status==='completed'&&j.action!=='question');
 }
 $('btnPapers').onclick=function(){
  $('maskPapers').classList.add('open');refreshList().catch(report);refreshCurrent(false);
 };
 $('paperMultiGraph').onclick=function(){host.openMultiGraph(paper&&paper.id);};
 $('paperImport').onclick=function(){var b=this;b.disabled=true;call('paper_choose',[]).then(function(r){if(!r.cancelled)return openPaper(r.id);}).catch(report).finally(function(){b.disabled=false;});};
 $('paperLibrary').onchange=function(){if(this.value)openPaper(this.value);};
 $('paperDeleteGraph').onclick=function(){if(!paper||!paper.graph||jobs.id||loading||submitting)return;var id=paper.id,revision=paper.revision,request=epoch;host.confirm('删除已保存的图谱？','将删除“'+paper.title+'”的整体总结、节点、关系、人工修正及关联问答。导入的 PDF 和提取文本保留，可重新生成。').then(function(yes){if(!yes)return;return call('paper_delete_graph',[id,revision]).then(function(r){if(request!==epoch)return;epoch++;paper=r.paper;selection=null;jobs.clear();loading=submitting=false;$('paperEvidence').textContent='图谱已删除，PDF 原文保留。';renderPaper(true);refreshList(id);refreshCurrent(false);host.toast(r.msg);});}).catch(report);};
 $('paperDelete').onclick=function(){if(!paper||jobs.id||loading||submitting)return;var id=paper.id,revision=paper.revision,request=epoch;host.confirm('从论文库删除这篇论文？','将永久删除应用内“'+paper.title+'”的 PDF 副本、提取文本、总结、图谱、人工修正和关联问答。电脑上最初导入的原文件保留。').then(function(yes){if(!yes)return;return call('paper_delete',[id,revision]).then(function(r){if(request!==epoch)return;epoch++;paper=null;pdfUrl='';selection=null;jobs.clear();loading=submitting=false;$('paperPdf').src='about:blank';$('paperTitle').textContent='论文理解图';$('paperReplaceLabel').style.display='none';$('paperWarnings').textContent='所选论文已从应用内移除，原始导入文件保留。';['paperSummary','paperEvidence','paperAnswer','paperAnswerSources'].forEach(function(key){$(key).textContent='';});renderPaper(false);renderGraph();renderSelection();status('论文已删除');refreshList('');host.toast(r.msg);});}).catch(report);};
 $('paperReplace').onchange=updateControls;
 $('paperGenerate').onclick=function(){if(paper)submit('paper_generate',[paper.id]);};
 $('paperAsk').onclick=function(){
  if(!selection)return;var question=$('paperQuestion').value.trim();if(!question){host.toast('请输入关于所选内容的问题');return;}
  submit('paper_question',[paper.id,question,selection.type,selection.item.id]);
 };
 $('paperOpenPdf').onclick=function(){if(paper)call('paper_open_pdf',[paper.id]).catch(report);};
 $('paperPageGo').onclick=function(){if(paper)reader.show(Number($('paperPage').value));};
 $('paperView').onchange=$('paperFilter').oninput=renderGraph;
 $('paperZoomIn').onclick=function(){zoom=Math.min(2,zoom+.15);renderGraph();};$('paperZoomOut').onclick=function(){zoom=Math.max(.5,zoom-.15);renderGraph();};
 $('paperFit').onclick=function(){zoom=Math.max(.5,Math.min(1,($('paperGraphScroll').clientWidth-24)/620));renderGraph();};
 document.querySelectorAll('[data-paper-tab]').forEach(function(b){b.onclick=function(){tab(b.dataset.paperTab);};});
 return {removed:function(id){if(paper&&paper.id===id){epoch++;paper=null;selection=null;jobs.clear();loading=submitting=false;pdfUrl='';$('paperPdf').src='about:blank';$('paperTitle').textContent='论文理解图';['paperSummary','paperEvidence','paperAnswer','paperAnswerSources'].forEach(function(key){$(key).textContent='';});renderPaper(false);renderGraph();renderSelection();status('论文已删除');}refreshList('');},open:function(id,evidence){$("maskPapers").classList.add("open");return openPaper(id,evidence);}};

};
