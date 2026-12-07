/* Source for the offline paper workbench; embedded by scripts/embed_ui_vendor.py. */
window.createPaperWorkspace=function(host){
 'use strict';
 var $=function(id){return document.getElementById(id);},paper=null,pdfUrl='',selection=null,epoch=0,jobId='',jobPaper='',polling=false,zoom=1;
 var kinds={question:'研究问题',method:'核心方法',module:'关键模块',formula:'公式',setup:'实验设置',result:'实验结果',conclusion:'结论',assumption:'前提假设',limitation:'局限'};
 var relations={proposes:'提出',contains:'包含',uses:'使用',evaluates:'验证',reports:'报告',supports:'支持',limits:'限制',assumes:'假设',compares:'对比'};
 var colors={question:'#3979bb',method:'#5c65ba',module:'#5c65ba',formula:'#5c65ba',setup:'#378573',result:'#378573',conclusion:'#a86d25',assumption:'#a86d25',limitation:'#b65c59'};
 function call(method,args){return host.rpc(method,args).then(function(r){if(!r||r.ok===false)throw new Error(r&&r.msg||'操作失败');return r;});}
 function report(error){host.toast(error.message||String(error));}
 function text(tag,content,className){var el=document.createElement(tag);el.textContent=content;if(className)el.className=className;return el;}
 function status(message){$('paperStatus').textContent=message;}
 function normalize(value){return String(value).normalize('NFKC').replace(/\s+/g,' ').trim();}
 function refreshList(id){return call('papers_list',[]).then(function(r){var select=$('paperLibrary');select.innerHTML='';select.appendChild(new Option(r.items.length?'选择论文':'尚未导入论文',''));r.items.forEach(function(row){select.appendChild(new Option(row.title+' · '+row.pages+' 页'+(row.has_graph?' · 已有图谱':''),row.id));});select.value=id||paper&&paper.id||'';});}
 function openPaper(id){var request=++epoch;selection=null;jobId='';if(!id)return;status('正在读取论文…');return call('paper_open',[id]).then(function(r){if(request!==epoch)return;paper=r.paper;pdfUrl=r.pdf_url;renderPaper(true);refreshList(id);if(r.job_id)watchJob(r.job_id,id);}).catch(report);}
 function renderPaper(resetPdf){
  $('paperGenerate').disabled=!paper||!!jobId||!!(paper&&paper.graph&&!$('paperReplace').checked);$('paperAsk').disabled=!selection||!!jobId;$('paperDeleteGraph').disabled=!paper||!paper.graph||!!jobId;$('paperDelete').disabled=!paper||!!jobId;
  if(!paper)return;
  $('paperReplaceLabel').style.display=paper.graph?'block':'none';if(resetPdf)$('paperReplace').checked=false;$('paperTitle').textContent=paper.title;
  $('paperWarnings').textContent=((paper.ocr_pages||[]).length?' 已自动 OCR '+paper.ocr_pages.length+' 页，识别文字/公式可能有误，请核对原页。':'')+((paper.ocr_errors||[]).length?' OCR 失败页：'+paper.ocr_errors.map(function(e){return e.page+'（'+e.error+'）';}).join('；')+'。':'')+(paper.blank_pages.length?'第 '+paper.blank_pages.join('、')+' 页没有可提取文字，当前分析不覆盖这些页面。':'')+(paper.graph?' 已处理 '+paper.graph.chunks+' 个文本分块；'+paper.graph.rejected+' 条无效抽取已丢弃。引句位置已核对，关系含义仍需人工核验。':' 扫描页导入时自动本机 OCR。生成使用已配置的 API，最多 24 个分块。');
  $('paperPage').max=paper.pages;$('paperPage').value=1;
  if(resetPdf)$('paperPdf').src=pdfUrl+'#page=1&view=FitH';
  status(paper.graph?'图谱已保存 · '+paper.graph.nodes.length+' 个节点 / '+paper.graph.edges.length+' 条关系':'PDF 已导入，请生成总结与理解图');
  renderSummary();renderGraph();renderSelection();
  if(resetPdf){$('paperAnswer').textContent='';$('paperAnswerSources').innerHTML='';var last=(paper.questions||[]).slice(-1)[0];if(last)showAnswer(last);}
 }
 function evidenceButton(e,label){var button=text('button',label||('第 '+e.page+' 页 · '+e.quote.slice(0,55)), 'paper-evidence-link');button.onclick=function(){showEvidence(e);};return button;}
 function renderSummary(){var box=$('paperSummary');box.innerHTML='';if(paper.graph&&paper.graph.summary_stale)box.appendChild(text('p','论文内容或图谱已有变更；下方总结生成于变更前，请重新生成并核对。','paper-warning'));if(!paper.graph){box.appendChild(text('p','先生成总结与理解图。','sub'));return;}(paper.graph.summary||[]).forEach(function(item){var card=text('article','','paper-summary-card');card.appendChild(text('h4',item.section));card.appendChild(text('p',item.text));item.evidence.forEach(function(e){card.appendChild(evidenceButton(e));});box.appendChild(card);});}
 function showEvidence(e){
  var block=paper.blocks.find(function(b){return b.id===e.block_id;});if(!block)return;
  $('paperPage').value=e.page;$('paperPdf').src=pdfUrl+'#page='+e.page+'&view=FitH';
  var box=$('paperEvidence');box.innerHTML='';box.appendChild(text('b','第 '+e.page+' 页 · '+e.block_id));
  var source=normalize(block.text),quote=normalize(e.quote),at=source.indexOf(quote),p=text('p','');p.className='paper-source-text';
  if(at>=0){p.appendChild(document.createTextNode(source.slice(0,at)));p.appendChild(text('mark',source.slice(at,at+quote.length)));p.appendChild(document.createTextNode(source.slice(at+quote.length)));}else p.textContent=source;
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
  var box=$('paperSelection');box.innerHTML='';$('paperAsk').disabled=!selection||!!jobId;
  if(!selection){box.appendChild(text('p','点击节点或连线，查看原文证据、关联内容并提问。','sub'));return;}
  var item=selection.item;box.appendChild(text('h4',selection.type==='node'?item.label:relations[item.relation]));box.appendChild(text('p',item.description||'暂无说明'));
  box.appendChild(text('small',(item.verified?'用户已核验':'AI 生成，待人工核验')+(selection.type==='edge'?' · '+(item.level==='inferred'?'跨段归纳':'原文明示（模型判断）'):'')));
  item.evidence.forEach(function(e){box.appendChild(evidenceButton(e));});
  if(selection.type==='node'){var links=paper.graph.edges.filter(function(e){return e.source===item.id||e.target===item.id;});if(links.length)box.appendChild(text('h4','关联关系'));links.forEach(function(e){var other=paper.graph.nodes.find(function(n){return n.id===(e.source===item.id?e.target:e.source);});var b=text('button',relations[e.relation]+' · '+(other?other.label:''),'paper-evidence-link');b.onclick=function(){select('edge',e);};box.appendChild(b);});}
  var edit=document.createElement('details');edit.appendChild(text('summary','纠正内容与人工核验'));var label=document.createElement(selection.type==='node'?'input':'select');label.id='paperEditLabel';label.className='gx-in';
  if(selection.type==='node'){label.value=item.label;label.maxLength=90;}else Object.keys(relations).forEach(function(key){label.appendChild(new Option(relations[key],key));});if(selection.type==='edge')label.value=item.relation;
  edit.appendChild(label);var description=document.createElement('textarea');description.id='paperEditDescription';description.className='gx-in';description.value=item.description;description.maxLength=1000;edit.appendChild(description);
  var checked=document.createElement('label'),check=document.createElement('input');check.type='checkbox';check.id='paperEditVerified';check.checked=!!item.verified;checked.appendChild(check);checked.appendChild(document.createTextNode(' 我已核对原文'));edit.appendChild(checked);
  var save=text('button','保存修正');save.id='paperEditSave';save.onclick=function(){var values={description:description.value,verified:check.checked};values[selection.type==='node'?'label':'relation']=label.value;var id=item.id,type=selection.type;call('paper_update_item',[paper.id,type,id,values,paper.revision]).then(function(r){paper=r.paper;selection={type:type,item:paper.graph[type==='node'?'nodes':'edges'].find(function(n){return n.id===id;})};renderGraph();renderSelection();renderSummary();host.toast('修正已保存');}).catch(report);};edit.appendChild(save);box.appendChild(edit);
 }
 function showAnswer(result){$('paperAnswer').innerHTML=host.format(result.answer);var box=$('paperAnswerSources');box.innerHTML='';if(result.warning)box.appendChild(text('p',result.warning,'paper-warning'));(result.sources||[]).forEach(function(e){box.appendChild(evidenceButton(e,'['+e.ref+'] 第 '+e.page+' 页 · '+e.quote.slice(0,60)));});}
 function watchJob(id,paperId){jobId=id;jobPaper=paperId;$('paperGenerate').disabled=true;$('paperDeleteGraph').disabled=true;$('paperDelete').disabled=true;$('paperAsk').disabled=true;$('paperCancel').disabled=false;status('任务已启动');}
 function checkJob(){
  if(!jobId||polling)return;polling=true;var id=jobId,paperId=jobPaper,request=epoch;
  call('paper_job',[id]).then(function(r){if(id!==jobId||request!==epoch)return;var j=r.job;status(j.status==='cancelling'?'正在取消，等待当前请求结束…':j.progress);if(j.action==='question'&&j.answer){$('paperAnswer').textContent=j.answer;}
   if(!['running','cancelling'].includes(j.status)){jobId='';$('paperCancel').disabled=true;$('paperDeleteGraph').disabled=!paper||!paper.graph;$('paperDelete').disabled=!paper;$('paperGenerate').disabled=!!(paper&&paper.graph&&!$('paperReplace').checked);$('paperAsk').disabled=!selection;
    if(j.status==='completed'){if(j.action==='generate'){call('paper_open',[paperId]).then(function(next){if(request===epoch){paper=next.paper;pdfUrl=next.pdf_url;selection=null;renderPaper(false);refreshList(paper.id);}}).catch(report);}else{showAnswer(j.result);status('回答已保存 · 引用位置可核查');}}
    else status(j.status==='cancelled'?'已取消，原图保留':'任务失败：'+j.error);
   }
  }).catch(function(e){if(request===epoch){status(e.message);jobId='';$('paperCancel').disabled=true;$('paperGenerate').disabled=!!(paper&&paper.graph&&!$('paperReplace').checked);}}).finally(function(){polling=false;});
 }
 $('btnPapers').onclick=function(){document.getElementById('maskPapers').classList.add('open');refreshList().catch(report);};
 $('paperMultiGraph').onclick=function(){host.openMultiGraph(paper&&paper.id);};
 $('paperImport').onclick=function(){var b=this;b.disabled=true;call('paper_choose',[]).then(function(r){if(!r.cancelled)return openPaper(r.id);}).catch(report).finally(function(){b.disabled=false;});};
 $('paperLibrary').onchange=function(){if(this.value)openPaper(this.value);};
 $('paperDeleteGraph').onclick=function(){if(!paper||!paper.graph||jobId)return;var id=paper.id,revision=paper.revision,request=epoch;host.confirm('删除已保存的图谱？','将删除“'+paper.title+'”的整体总结、节点、关系、人工修正及关联问答。导入的 PDF 和提取文本保留，可重新生成。').then(function(yes){if(!yes)return;return call('paper_delete_graph',[id,revision]).then(function(r){if(request!==epoch)return;epoch++;paper=r.paper;selection=null;jobId='';$('paperEvidence').textContent='图谱已删除，PDF 原文保留。';renderPaper(true);refreshList(id);host.toast(r.msg);});}).catch(report);};
 $('paperDelete').onclick=function(){if(!paper||jobId)return;var id=paper.id,revision=paper.revision,request=epoch;host.confirm('从论文库删除这篇论文？','将永久删除应用内“'+paper.title+'”的 PDF 副本、提取文本、总结、图谱、人工修正和关联问答。电脑上最初导入的原文件保留。').then(function(yes){if(!yes)return;return call('paper_delete',[id,revision]).then(function(r){if(request!==epoch)return;epoch++;paper=null;pdfUrl='';selection=null;jobId='';$('paperPdf').src='about:blank';$('paperTitle').textContent='论文理解图';$('paperReplaceLabel').style.display='none';$('paperWarnings').textContent='所选论文已从应用内移除，原始导入文件保留。';['paperSummary','paperEvidence','paperAnswer','paperAnswerSources'].forEach(function(key){$(key).textContent='';});renderPaper(false);renderGraph();renderSelection();status('论文已删除');refreshList('');host.toast(r.msg);});}).catch(report);};
 $('paperReplace').onchange=function(){$('paperGenerate').disabled=!!jobId||!!(paper&&paper.graph&&!this.checked);};
 $('paperGenerate').onclick=function(){if(!paper)return;var id=paper.id,request=epoch;call('paper_generate',[id]).then(function(r){if(request===epoch)watchJob(r.job_id,id);}).catch(report);};
 $('paperCancel').onclick=function(){if(jobId)call('paper_cancel',[jobId]).then(function(r){status(r.msg);}).catch(report);};
 $('paperAsk').onclick=function(){if(!selection)return;var question=$('paperQuestion').value.trim();if(!question){host.toast('请输入关于所选内容的问题');return;}var request=epoch;call('paper_question',[paper.id,question,selection.type,selection.item.id]).then(function(r){if(request!==epoch)return;$('paperAnswer').textContent='';$('paperAnswerSources').innerHTML='';watchJob(r.job_id,paper.id);tab('question');}).catch(report);};
 $('paperOpenPdf').onclick=function(){if(paper)call('paper_open_pdf',[paper.id]).catch(report);};
 $('paperPageGo').onclick=function(){if(!paper)return;var page=Math.max(1,Math.min(paper.pages,Number($('paperPage').value)||1));$('paperPdf').src=pdfUrl+'#page='+page+'&view=FitH';};
 $('paperView').onchange=$('paperFilter').oninput=renderGraph;
 $('paperZoomIn').onclick=function(){zoom=Math.min(2,zoom+.15);renderGraph();};$('paperZoomOut').onclick=function(){zoom=Math.max(.5,zoom-.15);renderGraph();};
 $('paperFit').onclick=function(){zoom=Math.max(.5,Math.min(1,($('paperGraphScroll').clientWidth-24)/620));renderGraph();};
 document.querySelectorAll('[data-paper-tab]').forEach(function(b){b.onclick=function(){tab(b.dataset.paperTab);};});
 setInterval(checkJob,500);
 return {removed:function(id){if(paper&&paper.id===id){epoch++;paper=null;selection=null;jobId='';pdfUrl='';$('paperPdf').src='about:blank';$('paperTitle').textContent='论文理解图';['paperSummary','paperEvidence','paperAnswer','paperAnswerSources'].forEach(function(key){$(key).textContent='';});renderPaper(false);renderGraph();renderSelection();status('论文已删除');}refreshList('');},open:function(id,evidence){$("maskPapers").classList.add("open");return openPaper(id).then(function(){if(evidence&&paper&&paper.id===id)showEvidence(evidence);});}};

};
