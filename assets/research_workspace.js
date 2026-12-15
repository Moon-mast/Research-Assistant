/* Native research workspace, embedded for offline desktop loading. */
window.createResearchWorkspace=function(host){
 'use strict';var $=function(id){return document.getElementById(id);},selected=new Set(),reports=[],current=null,submitting=false,refreshing=false,lastExport='',sequence=0,weeklyLoading=false,importResult=null,refreshSequence=0,retentionDirty=false;
 function call(method,args){return host.rpc(method,args).then(function(r){if(!r||r.ok===false)throw new Error(r&&r.msg||'操作失败');return r;});}
 function error(e){host.toast(e.message||String(e));}
 function el(tag,value,cls){var node=document.createElement(tag);node.textContent=value||'';if(cls)node.className=cls;return node;}
 var network=window.createResearchNetwork({rpc:host.rpc,error:error,openPaper:host.openPaper});
 function tab(name){document.querySelectorAll('[data-research-tab]').forEach(function(b){b.classList.toggle('active',b.dataset.researchTab===name);});document.querySelectorAll('[data-research-pane]').forEach(function(p){p.hidden=p.dataset.researchPane!==name;});if(name==='discovery')loadWeekly(false);}
 var jobs=window.createWorkspaceJobs('research',call,function(job){
  if(job.action==='team')displayAgents($('researchTeamProgress'),job.agent_trace||[]);
 },finishJob,resume);
 var teamHint=el('div','','research-team');teamHint.id='researchTeamHint';teamHint.hidden=true;
 teamHint.appendChild(el('strong','多智能体协作研究'));
 teamHint.appendChild(el('p','规划员分解问题，检索员在所选页中取证，分析员撰写，审查员可补检或退回修订。最多 3 轮、7 次模型请求（不含重试）。只发送问题、候选证据与草稿，不访问外部网站。','sub'));
 var teamProgress=el('ol');teamProgress.id='researchTeamProgress';teamHint.appendChild(teamProgress);
 $('researchPreview').before(teamHint);
 function displayAgents(box,events){
  box.replaceChildren();
  events.forEach(function(row){
   var li=el('li');li.dataset.decision=row.action;
   li.appendChild(el('b',row.role));li.appendChild(document.createTextNode(' · '+row.detail));box.appendChild(li);
  });
 }
 function refresh(){
  var request=++refreshSequence;refreshing=true;updateControls();
  return call('research_boot',[]).then(function(r){
   if(request!==refreshSequence)return;
   if(!jobs.id&&r.active_job_id)jobs.watch(r.active_job_id);
   jobs.checkpoints(r.checkpoints);
   var select=$('researchWorkflow'),value=select.value;select.innerHTML='';r.workflows.forEach(function(w){select.appendChild(new Option(w.name,w.id));});select.value=value||'summary';$('researchLimits').textContent=r.limits;renderLibrary(r.papers);renderImportResult(r.papers);renderVersions(r.version_groups||[]);reports=r.reports;renderReports();if(r.retention){if(!retentionDirty)$('researchRetention').value=String(r.retention.days);$('researchRetentionStatus').textContent=r.retention.days?'未更新或打开满 '+r.retention.days+' 天的成果自动清理；每天检查，关闭应用期间顺延至下次启动。':'已关闭自动清理。';}if(current&&!reports.some(function(item){return item.id===current.id;}))clearReport();
  }).finally(function(){if(request===refreshSequence){refreshing=false;updateControls();}});
 }
 function clearReport(){sequence++;$('researchNetworkDelete').disabled=true;$('researchNetworkSnapshot').value='';network.clear();current=null;lastExport='';$('researchOpenExport').disabled=true;$('researchKeepReport').disabled=true;$('researchExportStatus').textContent='';$('researchReportTitle').textContent='选择一份成果';$('researchReportBody').textContent='';$('researchEvidence').textContent='';$('researchExportPdf').disabled=$('researchExportWord').disabled=$('researchDeleteReport').disabled=true;}
 function renderLibrary(papers){var box=$('researchLibrary');box.innerHTML='';selected.forEach(function(id){if(!papers.some(function(p){return p.id===id;}))selected.delete(id);});if(!papers.length)box.appendChild(el('p','导入 PDF 后，在这里选择用于科研任务的文献。','sub'));papers.forEach(function(p){var row=el('label','','research-library-row'),check=document.createElement('input');check.type='checkbox';check.checked=selected.has(p.id);check.dataset.researchPaper=p.id;check.onchange=function(){if(check.checked&&selected.size>=30){check.checked=false;host.toast('最多选择 30 篇论文');return;}if(check.checked)selected.add(p.id);else selected.delete(p.id);updateSelected();};row.appendChild(check);var content=el('span','');content.appendChild(el('b',p.title));content.appendChild(el('small',p.pages+' 页'+(p.has_graph?'，已有理解图':'')+((p.ocr_pages||[]).length?' · OCR '+p.ocr_pages.length+' 页':'')+((p.blank_pages||[]).length?' · '+p.blank_pages.length+' 页无文本':'')+((p.ocr_errors||[]).length?' · OCR 有失败页':'')));row.appendChild(content);var open=el('button','阅读');open.type='button';open.onclick=function(event){event.preventDefault();host.openPaper(p.id);};row.appendChild(open);var remove=el('button','删除');remove.type='button';remove.className='danger';remove.onclick=function(event){event.preventDefault();host.confirm('从论文库删除“'+p.title+'”？','将删除应用内 PDF 副本、提取文本、理解图和关联问答；最初导入的原文件及已生成的成果文档保留。').then(function(yes){if(!yes)return;return call('paper_delete',[p.id,p.revision]).then(function(r){selected.delete(p.id);importResult=null;if(host.paperDeleted)host.paperDeleted(p.id);host.toast(r.msg);$('researchStatus').textContent=r.msg;return refresh();});}).catch(function(e){error(e);refresh().catch(error);});};row.appendChild(remove);box.appendChild(row);});updateSelected();}
 function renderImportResult(papers){var box=$('researchImportResult');box.innerHTML='';if(!importResult)return;var live=new Map(papers.map(function(p){return[p.id,p];})),imports=(importResult.imported||[]).filter(function(item){return live.has(item.id);});if((importResult.imported||[]).length&&!imports.length){importResult=null;return;}imports.forEach(function(item){var row=el('div','','research-import-notice');row.dataset.paperId=item.id;row.appendChild(el('p',live.get(item.id).title+(item.existing?'（相同内容已入库，沿用库内版本）':'')+((item.ocr_pages||[]).length?' · 已 OCR '+item.ocr_pages.length+' 页':'')));(item.ocr_errors||[]).forEach(function(e){row.appendChild(el('p','第 '+e.page+' 页 OCR 失败：'+e.error,'paper-warning'));});box.appendChild(row);});(importResult.errors||[]).forEach(function(e){box.appendChild(el('p',(e.name||e.id)+'：'+e.error,'paper-warning'));});if(importResult.note)box.appendChild(el('p',importResult.note,'sub'));var clear=el('button','清除本次导入提示');clear.onclick=function(){importResult=null;box.innerHTML='';};box.appendChild(clear);}
 function renderVersions(groups){var box=$('researchVersions');box.innerHTML='';groups.forEach(function(group){var card=el('section','','research-summary-card');card.appendChild(el('h3','发现疑似重复论文，请选择保留版本'));card.appendChild(el('p',group.reason,'sub'));var revisions={};group.papers.forEach(function(p){revisions[p.id]=p.revision;});function resolve(keep){var action=function(){return call('research_resolve_versions',[group.key,revisions,keep]).then(function(r){(r.removed||[]).forEach(function(id){selected.delete(id);if(host.paperDeleted)host.paperDeleted(id);});if((r.removed||[]).length)importResult=null;$('researchStatus').textContent=r.msg;host.toast((r.errors||[]).length?r.msg+'；'+r.errors.join('；'):r.msg);return refresh();}).catch(function(e){error(e);refresh().catch(error);});};if(!keep)return action();var kept=group.papers.find(function(p){return p.id===keep;});host.confirm('保留《'+kept.title+'》'+(kept.version?' v'+kept.version:'')+'？','将从论文库移除：'+group.papers.filter(function(p){return p.id!==keep;}).map(function(p){return p.title+(p.version?' v'+p.version:'');}).join('、')+'。这些版本的应用内 PDF、图谱和问答会删除；原始导入文件及已生成成果保留。').then(function(yes){if(yes)action();});}
 group.papers.forEach(function(p){var row=el('div','','research-actions');row.appendChild(el('span',p.title+' · '+p.pages+' 页'+(p.version?' · v'+p.version:' · 版本未知')+(p.id===group.recommended_id?' · 建议保留新版':'')));var read=el('button','阅读此版本');read.onclick=function(){host.openPaper(p.id);};row.appendChild(read);var keep=el('button','保留此版本',p.id===group.recommended_id?'primary':'');keep.onclick=function(){resolve(p.id);};row.appendChild(keep);card.appendChild(row);});var all=el('button','全部保留');all.onclick=function(){resolve('');};card.appendChild(all);box.appendChild(card);});}
 $('researchCheckVersions').onclick=function(){call('research_versions',[true]).then(function(r){renderVersions(r.groups);if(!r.groups.length)host.toast('没有发现需要选择的重复版本');}).catch(error);};
 var previewKey='',previewList=el('div');previewList.id='researchRetrieved';$('researchPreview').after(previewList);
 function updateSelected(){$('researchSelected').textContent='已选 '+selected.size+' 篇（最多 30 篇）';$('researchPreview').textContent='运行前请检查页码和请求次数';previewList.replaceChildren();teamHint.hidden=$('researchWorkflow').value!=='team';}
 function renderRetrieval(box,data){
  if(!data||!data.hits)return;
  var detail=el('details');detail.className='research-ranked';
  detail.appendChild(el('summary','召回证据 · '+data.hits.length+' 段 · 命中 '+data.index_hits+' 个本机索引'));
  detail.appendChild(el('p',data.method+'。分数仅用于本次文内排序，不表示结论可信度。','sub'));
  data.hits.forEach(function(hit){
   var b=el('button',hit.title+' · 第 '+hit.page+' 页 · '+hit.block_id+' · '+(hit.matched?'重排 '+hit.rerank+' / BM25 '+hit.bm25+' / 向量 '+hit.vector:'背景材料，未可靠命中'),'paper-evidence-link');
   b.appendChild(el('small',hit.quote,'paper-source-text'));
   b.onclick=function(){host.openPaper(hit.paper_id,hit);};
   detail.appendChild(b);
  });
  box.appendChild(detail);
 }
 function showPreview(r){
  if(previewKey!==JSON.stringify(args()))return;
  $('researchPreview').textContent=r.coverage+($('researchWorkflow').value==='team'?'':' 预计 '+r.requests+' 次模型请求，选中 '+r.blocks+'/'+r.total_blocks+' 个原文块。');
  previewList.replaceChildren();renderRetrieval(previewList,r.retrieval);
 }
 function auditPanel(report,check,box){
  box.replaceChildren();box.id='researchAudit';box.className='research-ranked';
  var action=el('button','对照本地原文复核');action.id='researchVerify';
  action.disabled=!!jobs.id||submitting;
  action.onclick=function(){submit('research_verify',[report.id,report.revision]);};
  box.appendChild(action);
  if(!check){box.appendChild(el('p','可在本机检查引句、数值、单位及结论措辞，不调用模型。','sub'));return;}
  var library=check.mode==='library'?'已在库内定位 '+check.reviewed+'/'+check.citations+' 条引句。':'按保存的引句快照检查。';
  box.appendChild(el('p',library+' 共 '+check.claims+' 条陈述，'+check.numbers+' 处数字，'+check.flagged+' 条需复核。',check.flagged?'paper-warning':'sub'));
  box.appendChild(el('p',check.note,'sub'));
  check.findings.forEach(function(row){
   var item=el('details');item.appendChild(el('summary',row.location+' · '+row.issues[0]));
   item.appendChild(el('p',row.text));
   row.issues.slice(1).forEach(function(s){item.appendChild(el('p',s,'paper-warning'));});
   report.citations.filter(function(c){return row.refs.includes(c.ref);}).forEach(function(c){
    item.appendChild(el('p','['+c.ref+'] '+c.quote,'paper-source-text'));item.appendChild(citation(c));
   });
   box.appendChild(item);
  });
  if(check.flagged>check.findings.length)box.appendChild(el('p','仅列出前 100 条提醒。','sub'));
 }
 function args(){return[$('researchWorkflow').value,Array.from(selected),$('researchQuestion').value,Number($('researchFirst').value)||1,Number($('researchLast').value)||0,$('researchLanguage').value];}
 function renderReports(){var snapshots=$('researchNetworkSnapshot'),value=current&&current.id||snapshots.value;snapshots.innerHTML='';snapshots.appendChild(new Option('选择已保存图谱',''));reports.filter(function(r){return r.workflow==='multi-network'||r.workflow==='multi-study';}).forEach(function(r){var date=new Date(r.updated/1000000);snapshots.appendChild(new Option(r.title+' · '+date.toLocaleString(),r.id));});snapshots.value=value;$('researchNetworkDelete').disabled=!snapshots.value;var box=$('researchReports');box.innerHTML='';if(!reports.length)box.appendChild(el('p','完成科研任务或导入 CSV 后，成果会保存在这里。','sub'));reports.forEach(function(r){var b=el('button',r.title,'research-report-entry');b.onclick=function(){openReport(r.id);};box.appendChild(b);});}
 function citation(source){var button=el('button','['+source.ref+'] '+source.title+(source.page?'，第 '+source.page+' 页':'，摘要'),'paper-evidence-link');button.onclick=function(){var box=$('researchEvidence');box.innerHTML='';box.appendChild(el('b',source.title+(source.page?'，第 '+source.page+' 页':'，摘要')));box.appendChild(el('p',source.quote,'paper-source-text'));var open=el('button','定位原文');open.onclick=function(){if(source.url)host.rpc('open_external',[source.url]).catch(error);else host.openPaper(source.paper_id,source);};box.appendChild(open);};return button;}
 function renderReport(report){current=report;$('researchNetworkSnapshot').value=report.id;$('researchNetworkDelete').disabled=!$('researchNetworkSnapshot').value;$('researchKeepReport').disabled=false;$('researchKeepReport').textContent=report.keep?'取消永久保留':'永久保留此成果';lastExport='';$('researchOpenExport').disabled=true;$('researchExportStatus').textContent='';$('researchReportTitle').textContent=report.title;$('researchExportPdf').disabled=$('researchExportWord').disabled=$('researchDeleteReport').disabled=false;var box=$('researchReportBody');box.innerHTML='';report.scope.forEach(function(note){box.appendChild(el('p',note,'sub'));});
  report.sections.forEach(function(s){box.appendChild(el('h3',s.heading));s.paragraphs.forEach(function(p){box.appendChild(el('p',(p.proposal?'建议（待验证）：':'')+p.text+(p.refs.length?' '+p.refs.map(function(r){return'['+r+']';}).join(' '):'')));});if(s.table){var wrap=el('div','','research-table-wrap'),table=document.createElement('table'),head=document.createElement('tr');s.table.columns.concat(s.table.computed?[]:['依据']).forEach(function(label){head.appendChild(el('th',label));});table.appendChild(head);s.table.rows.forEach(function(row){var tr=document.createElement('tr');row.cells.concat(s.table.computed?[]:[row.refs.map(function(r){return'['+r+']';}).join(' ')]).forEach(function(value){tr.appendChild(el('td',value));});table.appendChild(tr);});wrap.appendChild(table);box.appendChild(wrap);}if(s.code)box.appendChild(el('pre',s.code,'research-code'));});
  if(report.citation_graph){network.render(report.citation_graph,report);box.appendChild(el('h3','库内引用关系'));box.appendChild(el('p',report.citation_graph.note,'sub'));var nodes=report.citation_graph.nodes;nodes.slice().sort(function(a,b){return b.rank-a.rank;}).forEach(function(n){box.appendChild(el('p',n.label+'：库内被引 '+n.in_degree+' 次，PageRank '+n.rank.toFixed(4)));});report.citation_graph.edges.forEach(function(e){var a=nodes.find(function(n){return n.id===e.source;}),b=nodes.find(function(n){return n.id===e.target;});box.appendChild(el('p',a.label+' → '+b.label+'（第 '+e.page+' 页）'));});}
  if(report.auto_exports){var exports=el('div','','research-actions');Object.keys(report.auto_exports).forEach(function(fmt){var open=el('button','打开已生成的 '+(fmt==='docx'?'Word':'PDF'));open.onclick=function(){call('research_open_export',[report.auto_exports[fmt]]).catch(error);};exports.appendChild(open);});box.insertBefore(exports,box.firstChild);}
  report.citations.forEach(function(source){box.appendChild(citation(source));});$('researchEvidence').textContent='点击证据查看原文引句。';
  renderRetrieval(box,report.retrieval);
  if(report.team){
   var team=el('section','','research-team');team.id='researchTeamResult';
   team.appendChild(el('strong',(report.team.status==='accepted'?'协作审查通过':'证据不足，未采纳草稿')+' · '+report.team.model));
   var events=el('ol');displayAgents(events,report.team.trace);team.appendChild(events);box.prepend(team);
  }
  if(report.workflow!=='csv' && report.workflow!=='multi-network'){
   var audit=el('section');auditPanel(report,report.verification,audit);box.prepend(audit);
  }
  call('research_image',[report.id]).then(function(r){if(current&&current.id===report.id&&r.url){var image=document.createElement('img');image.src=r.url;image.alt=report.citation_graph?'所选论文的显式引用关系图':'基于导入数据生成的图表';image.style.maxWidth='100%';box.insertBefore(image,box.firstChild);}}).catch(error);
 }
 function openReport(id){var request=++sequence;return call('research_report_open',[id]).then(function(r){if(request!==sequence)return;renderReport(r.report);tab((r.report.workflow||'').startsWith('multi-')?'network':'reports');}).catch(error);}
 function updateControls(){
  var busy=!!jobs.id||submitting||refreshing;
  if($('researchVerify'))$('researchVerify').disabled=busy;
  ['researchRun','researchEstimate','researchImport','researchDownload','researchPipelineRun','researchOcr','researchNetworkRun','researchNetworkOnly'].forEach(function(id){$(id).disabled=busy;});
  jobs.lock(busy);
 }
 function resume(item,restart){
  submit('research_resume',[item.id,restart],restart?'重新开始“'+item.label+'”？':'');
 }
 async function submit(method,params,confirmation,detail){
  if(jobs.id||submitting||refreshing)return;
  submitting=true;updateControls();
  try{
   if(confirmation&&!await host.confirm(confirmation,detail||'将放弃这次任务的断点，从头运行，可能再次消耗模型请求。'))return;
   if(jobs.id||refreshing)return;
   var r=await call(method,params);
   if(r.job_id)jobs.watch(r.job_id);
  }catch(e){error(e);refresh().catch(error);}
  finally{submitting=false;updateControls();}
 }
 function finishJob(j){
  if(referenceTools.finishJob(j)){updateControls();return;}
  if(j.action==='radar'){
   radar.load();updateControls();
   $('researchStatus').textContent=j.status==='completed'?(j.result.digest.error||'科研雷达已刷新'):j.error||'已取消刷新';return;
  }
  var result=j.result||{},status=$('researchStatus');
  if(j.action==='verify'&&j.status==='completed'){
   if(current&&current.id===result.checked_id&&current.revision===result.revision&&$('researchAudit')){
    auditPanel(current,result.verification,$('researchAudit'));
    status.textContent='原文复核结束 · 未调用模型';
   }else status.textContent='已切换成果，本次核验结果未显示';
   updateControls();return;
  }
  if(j.action==='lookup'&&j.status==='completed'){
   showPreview(result);status.textContent='本地检索结束 · 未调用模型';updateControls();return;
  }
  if(j.status!=='completed'){
   status.textContent=j.status==='cancelled'?'任务已取消；已完成步骤的成果保留':'任务失败：'+j.error;
  }else if(result.report_id){
   openReport(result.report_id);status.textContent=result.team_status==='insufficient'?'证据不足 · 仅保留核验记录':'成果已保存';
  }else{
   importResult=result;(result.imported||[]).forEach(function(item){if(item.id&&selected.size<30)selected.add(item.id);});
   tab('library');status.textContent=result.network_report_id?'导入完成，已自动生成多论文引用图谱':'导入 / OCR / 下载已完成';
  }
  refresh().then(function(){if(j.status==='completed'&&result.network_report_id&&!result.report_id&&!$('researchVersions').querySelector('section'))openReport(result.network_report_id);}).catch(error);
 }
 $('btnResearch').onclick=function(){$('maskResearch').classList.add('open');refresh().catch(error);};
 document.querySelectorAll('[data-research-tab]').forEach(function(b){b.onclick=function(){tab(b.dataset.researchTab);};});
 $('researchImport').onclick=function(){submit('research_import_choose',[]);};
 $('researchRefresh').onclick=function(){refresh().catch(error);};
 function pipelineArgs(){return[$('researchPipelineSelect').value,Array.from(selected),$('researchQuestion').value,Number($('researchFirst').value)||1,Number($('researchLast').value)||0,$('researchLanguage').value];}
 $('researchPipelinePreview').onclick=function(){call('research_pipeline_preview',pipelineArgs().slice(0,5)).then(function(r){$('researchPipelinePlan').textContent=r.name+'：'+r.stages.length+' 个步骤，预计 '+r.requests+' 次模型请求，自动生成 PDF / Word。';}).catch(error);};
 $('researchPipelineRun').onclick=function(){submit('research_pipeline',pipelineArgs());};
 $('researchOcr').onclick=function(){submit('research_ocr',[Array.from(selected)]);};
 $('researchToTasks').onclick=function(){tab('tasks');};
 $('researchEstimate').onclick=function(){
  var request=args();previewKey=JSON.stringify(request);
  if(['qa','compare','claim'].includes(request[0])){submit('research_lookup',request.slice(0,5));return;}
  var key=previewKey;
  call('research_preview',request).then(function(r){if(previewKey===key)showPreview(r);}).catch(error);
 };
 $('researchQuestion').addEventListener('input',updateSelected);
 $('researchRun').onclick=function(){teamProgress.replaceChildren();submit('research_run',args());};
 $('researchWorkflow').onchange=$('researchFirst').onchange=$('researchLast').onchange=$('researchLanguage').onchange=updateSelected;
 var defaultPrompt=$('researchQuestion').placeholder;
 $('researchWorkflow').addEventListener('change',function(){
  $('researchQuestion').placeholder=this.value==='claim'?'输入一条待核验陈述，注明模型、实验条件和数值':this.value==='team'?'输入需要协作研究的问题':defaultPrompt;
 });
 function exportReport(fmt){if(!current)return;var id=current.id;$('researchExportStatus').textContent='正在导出…';call('research_export_choose',[id,fmt]).then(function(r){if(r.cancelled){$('researchExportStatus').textContent='已取消导出';return;}lastExport=r.path;$('researchExportStatus').textContent='已保存：'+r.path;$('researchOpenExport').disabled=false;}).catch(function(e){$('researchExportStatus').textContent=e.message;error(e);});}
 $('researchExportPdf').onclick=function(){exportReport('pdf');};$('researchExportWord').onclick=function(){exportReport('docx');};$('researchOpenExport').onclick=function(){if(lastExport)call('research_open_export',[lastExport]).catch(error);};
 $('researchDeleteReport').onclick=function(){if(!current)return;var id=current.id,revision=current.revision;host.confirm('删除这份科研成果？','将删除应用内成果及缓存导出文件。通过“另存为”保存到其他目录的文档保留。').then(function(yes){if(!yes)return;return call('research_delete_report',[id,revision]).then(function(){if(current&&current.id===id)clearReport();refresh();});}).catch(error);};
 $('researchKeepReport').onclick=function(){if(!current)return;call('research_keep_report',[current.id,current.revision,!current.keep]).then(function(r){renderReport(r.report);return refresh();}).catch(error);};
 $('researchRetention').onchange=function(){retentionDirty=true;};
 $('researchRetentionSave').onclick=function(){call('research_retention_save',[Number($('researchRetention').value)]).then(function(){retentionDirty=false;host.toast('保留期限已保存，下次检查时生效');return refresh();}).catch(error);};
 $('researchCleanup').onclick=function(){host.confirm('清理过期科研成果？','按已保存的保留期限删除过期成果及内部导出缓存；永久保留的成果、论文和另存文档保留。清理后无法恢复。').then(function(yes){if(!yes)return;return call('research_cleanup',[]).then(function(r){host.toast(r.deferred?'有科研任务正在运行，已推迟清理':'已清理 '+r.removed+' 份成果'+(r.errors&&r.errors.length?'，部分成果清理失败':''));return refresh();});}).catch(error);};
 $('researchCsv').onclick=function(){call('research_csv_choose',[]).then(function(r){if(r.report_id){refresh();openReport(r.report_id);}}).catch(error);};
 var referenceTools=window.createReferenceTools({call:call,submit:submit,selected:selected,toast:host.toast,openPaper:host.openPaper});
 window.createChartVersions({call:call,selected:selected,toast:host.toast,openReport:openReport,refresh:refresh});
 var radar=window.createRadar({call:call,submit:submit,toast:host.toast,open:function(url){return call('open_external',[url]).catch(error);}});
 function renderRecommendations(r){
  $('researchSearchStatus').textContent=r.note;
  var box=$('researchSearchResults'),checked=new Set(Array.from(box.querySelectorAll('[data-arxiv-id]:checked')).map(function(c){return c.dataset.arxivId;}));box.innerHTML='';
  if(!r.items.length)box.appendChild(el('p','暂无候选论文，请先查询 arXiv。','sub'));
  r.items.forEach(function(item,index){
   var card=el('article','','research-summary-card'),label=el('label',''),check=document.createElement('input');check.type='checkbox';check.dataset.arxivId=item.id;check.checked=checked.has(item.id);label.appendChild(check);label.appendChild(document.createTextNode((index+1)+'. '+item.title));card.appendChild(label);
   card.appendChild(el('small',item.authors.join(', ')+'，'+item.published+(item.in_library?' · 已在论文库':'')));
   card.appendChild(el('p',item.why,'research-reason'));card.appendChild(el('p','新论文摘要依据（作者自述，未核实实验）：'+item.content_excerpt));
   (item.related_papers||[]).forEach(function(p){var detail=document.createElement('details');detail.appendChild(el('summary','关联库内论文：《'+p.title+'》'));detail.appendChild(el('p','第 '+(p.page||'?')+' 页正文摘录：'+p.quote,'sub'));var open=el('button','阅读这篇库内论文');open.onclick=function(){host.openPaper(p.id);};detail.appendChild(open);card.appendChild(detail);});
   var abstract=document.createElement('details');abstract.appendChild(el('summary','完整摘要'));abstract.appendChild(el('p',item.abstract));card.appendChild(abstract);
   card.appendChild(el('p',item.code_hint,'sub'));
   (item.code_urls||[]).forEach(function(url){var code=el('button','GitHub：'+url.replace('https://github.com/',''));code.onclick=function(){host.rpc('open_external',[url]).then(function(result){if(result&&result.ok===false)throw Error(result.msg||'打开失败');return call('research_click',[item.id]);}).then(function(){return recommend();}).catch(error);};card.appendChild(code);});
   var open=el('button','arXiv 页面');open.onclick=function(){host.rpc('open_external',[item.url]).then(function(result){if(result&&result.ok===false)throw Error(result.msg||'打开失败');return call('research_click',[item.id]);}).then(function(){return recommend();}).catch(error);};card.appendChild(open);
   [1,-1].forEach(function(value){var feedback=el('button',value===1?'点赞':'踩一下');feedback.setAttribute('aria-pressed',String(item.feedback===value));if(item.feedback===value)feedback.classList.add('primary');feedback.onclick=function(){call('research_feedback',[item.id,item.feedback===value?0:value]).then(function(){return recommend();}).catch(error);};card.appendChild(feedback);});
   if(item.feedback_hint)card.appendChild(el('small',item.feedback_hint));box.appendChild(card);
  });
 }
 function recommend(){return call('research_recommend',[$('researchCodeFirst').checked]).then(renderRecommendations);}
 $('researchRecommend').onclick=function(){recommend().catch(error);};
 $('researchCodeFirst').onchange=function(){recommend().catch(error);};
 $('researchSearch').onclick=function(){var b=this;b.disabled=true;$('researchSearchStatus').textContent='正在查询 arXiv…';call('research_search',[$('researchSearchText').value,$('researchNewest').checked,$('researchCodeFirst').checked]).then(renderRecommendations).catch(function(e){$('researchSearchStatus').textContent=e.message+'；可重试，原有结果保留。';error(e);}).finally(function(){b.disabled=false;});};
 $('researchDownload').onclick=function(){var ids=Array.from(new Set(Array.from(document.querySelectorAll('[data-arxiv-id]:checked')).map(function(c){return c.dataset.arxivId;})));submit('research_download',[ids]);};
 function loadWeekly(force){if(weeklyLoading)return;weeklyLoading=true;$('researchWeeklyRefresh').disabled=true;$('researchWeeklyStatus').textContent='正在获取本周热门论文…';return call('research_weekly',[force]).then(function(r){var box=$('researchWeeklyResults');box.innerHTML='';$('researchWeeklyStatus').textContent=(r.warning?r.warning+'；':'')+r.week+' · '+r.source+' 更新于 '+new Date(r.fetched_at*1000).toLocaleString()+(r.cached?'（缓存）':'');if(!r.items.length)box.appendChild(el('p','本周暂未收录论文，可稍后刷新。','sub'));r.items.forEach(function(item,index){var card=el('article','','research-summary-card'),label=el('label',''),check=document.createElement('input');check.type='checkbox';check.dataset.arxivId=item.id;label.appendChild(check);label.appendChild(document.createTextNode((index+1)+'. '+item.title));card.appendChild(label);card.appendChild(el('small','社区赞数 '+item.upvotes+' · '+item.published+' · '+item.authors.slice(0,4).join(', ')));var details=document.createElement('details');details.appendChild(el('summary','论文摘要'));details.appendChild(el('p',item.abstract));card.appendChild(details);var open=el('button','查看论文与社区讨论');open.onclick=function(){host.rpc('open_external',[item.community_url]).then(function(){return call('research_click',[item.id]);}).catch(error);};card.appendChild(open);box.appendChild(card);});}).catch(function(e){$('researchWeeklyStatus').textContent=e.message+'；请稍后重试。';}).finally(function(){weeklyLoading=false;$('researchWeeklyRefresh').disabled=false;});}
 $('researchWeeklyRefresh').onclick=function(){loadWeekly(true);};
 $('researchSearchText').addEventListener('keydown',function(event){if(event.key==='Enter'&&!$('researchSearch').disabled)$('researchSearch').click();});
 function networkArgs(full){return[Array.from(selected),$('researchNetworkTopic').value,full&&$('researchNetworkLatest').checked,full];}
 $('researchNetworkEstimate').onclick=function(){call('research_multi_preview',networkArgs(true)).then(function(r){$('researchNetworkPlan').textContent=r.papers+' 篇；正常模型调用 ≤ '+r.requests+' 次，上限 '+r.request_cap+' 次；单次输入预算 '+r.input_bytes_limit+' UTF-8 字节。'+r.note;}).catch(error);};
 $('researchNetworkOnly').onclick=function(){submit('research_multi_run',networkArgs(false));};
 $('researchNetworkRun').onclick=function(){submit('research_multi_run',networkArgs(true));};
 $('researchNetworkSnapshot').onchange=function(){$('researchNetworkDelete').disabled=!this.value;if(this.value)openReport(this.value);else clearReport();};
 $('researchNetworkDelete').onclick=function(){var id=$('researchNetworkSnapshot').value;if(!id)return;var row=reports.find(function(r){return r.id===id;});if(!row)return;host.confirm('删除当前保存图谱？','删除所选图谱及其内部缓存，不删除论文原文件、其他图谱和另存文档。').then(function(yes){if(!yes)return;return call('research_delete_report',[id,row.revision]).then(function(){if(current&&current.id===id)clearReport();return refresh();});}).catch(error);};
 $('researchNetworkCleanup').onclick=function(){call('research_multi_cleanup',[]).then(function(preview){if(!preview.count){host.toast('没有可清理的重复图谱');return;}return host.confirm('清理 '+preview.count+' 份重复图谱？','仅清理内容完全相同的引用图谱，每组保留最新一份。永久保留、被综合成果引用的图谱、综述和未来方向成果保留。').then(function(yes){if(!yes)return;return call('research_multi_cleanup',[preview.items]).then(function(r){host.toast('已清理 '+r.removed+' 份重复图谱');return refresh();});});}).catch(error);};
 $('researchNetworkToReport').onclick=function(){tab('reports');};
 // The host initializes its RPC bridge in the ready handler or its startup fallback.
 function restore(){if(!refreshSequence&&window.pywebview&&window.pywebview.api)refresh().catch(function(){ /* Opening the panel retries boot. */ });}
 window.addEventListener('pywebviewready',function(){setTimeout(restore,0);},{once:true});
 setTimeout(restore,1000);
 return {openNetwork:function(id){if(id&&selected.size<30)selected.add(id);$('maskResearch').classList.add('open');refresh().catch(error);tab('network');}};
};
