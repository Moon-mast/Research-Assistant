const assert=require('node:assert/strict');
const {spawn}=require('node:child_process');
const {once}=require('node:events');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require('playwright');
const {waitForResult}=require('./reader_test_helper.cjs');
(async()=>{
 const root=path.resolve(__dirname,'..');let browser,url,page,stderr='';
 const server=spawn((process.env.HARNESS_TEST_PYTHON||path.join(root,'.venv/Scripts/python.exe')),['-X','utf8','-B','examples/ui_bridge_fixture.py'],{cwd:root,windowsHide:true,env:{...process.env,HARNESS_TEST_RESEARCH:'1'},stdio:['ignore','pipe','pipe']});server.stderr.on('data',b=>stderr+=b);
 try{
  url=await new Promise((resolve,reject)=>{let output='';server.stdout.on('data',b=>{output+=b;try{resolve(JSON.parse(output.trim()).url);}catch{}});server.once('exit',()=>reject(Error(stderr)));});
  browser=await chromium.launch({channel:'msedge',headless:true});page=await browser.newPage({viewport:{width:1707,height:1000}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(()=>{window.pywebview={api:new Proxy({}, {get:(_,method)=>(...args)=>fetch('/bridge/'+method,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(args)}).then(r=>r.json())})};});
  const rpc=(method,...args)=>page.evaluate(([m,args])=>window.pywebview.api[m](...args),[method,args]);
  await page.goto(url);await page.waitForFunction(()=>document.querySelector('.gx-footnote').textContent.includes('模型已接入'));
  // The desktop welcome shortcuts open existing panels without submitting a prompt.
  await page.locator('[data-desk=paper]').click();
  await page.locator('#maskPapers.open #paperImport').waitFor();
  await page.locator('[data-close=maskPapers]').click();
  for(const [shortcut,pane] of [['network','network'],['library','library']]){
   await page.locator(`[data-desk=${shortcut}]`).click();
   await page.locator(`#maskResearch.open [data-research-pane=${pane}]`).waitFor();
   await page.locator('[data-close=maskResearch]').click();
  }
  assert.equal(await page.locator('#input').inputValue(),'');
  await page.locator('#btnResearch').click();await page.locator('#researchImport').click();await page.waitForFunction(()=>document.querySelectorAll('[data-research-paper]').length===2);
  for(const check of await page.locator('[data-research-paper]').all())await check.check();
  await page.screenshot({path:path.join(root,'build/ui-review/pipeline-library.png')});
  await page.locator('#researchToTasks').click();await page.locator('#researchWorkflow').selectOption('compare');await page.locator('#researchQuestion').fill('GraphWidget 方法和实验条件对比');
  await page.locator('#researchEstimate').click();await page.waitForFunction(()=>document.getElementById('researchPreview').textContent.includes('模型请求'));
  await page.locator('#researchRun').click();await page.waitForFunction(()=>document.getElementById('researchReportTitle').textContent==='对比测试成果');
  assert.equal(await page.locator('#researchReportBody table').count(),1);
  await page.locator('#researchReportBody .paper-evidence-link').first().click();assert.ok((await page.locator('#researchEvidence').textContent()).includes('第'));
  await page.locator('#researchExportPdf').click();await page.waitForFunction(()=>document.getElementById('researchExportStatus').textContent.includes('.pdf'));
  const pdf=(await page.locator('#researchExportStatus').textContent()).replace('已保存：','');assert.ok(fs.existsSync(pdf));
  await page.locator('#researchExportWord').click();await page.waitForFunction(()=>document.getElementById('researchExportStatus').textContent.includes('.docx'));
  const docx=(await page.locator('#researchExportStatus').textContent()).replace('已保存：','');assert.ok(fs.existsSync(docx));
  await page.screenshot({path:path.join(root,'build/ui-review/native-research-workspace.png')});
  await page.locator('[data-research-tab=data]').click();await page.locator('#researchCsv').click();await page.waitForFunction(()=>document.getElementById('researchReportTitle').textContent.includes('数据分析'));
  await page.waitForSelector('#researchReportBody img');
  for(const viewport of [{width:1120,height:780},{width:760,height:540},{width:480,height:640}]){
   await page.setViewportSize(viewport);const m=await page.locator('#maskResearch .gx-panel').evaluate(el=>({width:el.clientWidth,scroll:el.scrollWidth}));assert.ok(m.scroll<=m.width+2,JSON.stringify({viewport,m}));
  }
  await page.setViewportSize({width:1707,height:1000});await page.locator('#researchDeleteReport').click();await page.locator('#removeSavedCancel').click();assert.equal((await rpc('research_boot')).reports.length,2);
  await page.locator('#researchDeleteReport').click();await page.locator('#removeSavedConfirm').click();await page.waitForFunction(()=>document.getElementById('researchReportTitle').textContent==='选择一份成果');
  await page.evaluate(()=>fetch('/test/restart',{method:'POST',body:'{}'}));await page.reload();await page.waitForFunction(()=>document.querySelector('.gx-footnote').textContent.includes('模型已接入'));await page.locator('#btnResearch').click();
  await page.locator('[data-research-tab=reports]').click();await page.waitForSelector('.research-report-entry');await page.locator('.research-report-entry').first().click();await page.waitForFunction(()=>document.getElementById('researchReportTitle').textContent==='对比测试成果');
  await page.locator('[data-research-tab=library]').click();await page.locator('[data-research-paper]').first().check();
  await page.locator('#researchPipelinePreview').click();await page.waitForFunction(()=>document.getElementById('researchPipelinePlan').textContent.includes('4 个步骤'));
  await page.locator('#researchPipelineRun').click();await page.waitForFunction(()=>document.getElementById('researchReportTitle').textContent.startsWith('论文精读 ·'));
  await page.getByRole('button',{name:'打开已生成的 Word',exact:true}).waitFor();
  await page.locator('[data-research-tab=library]').click();await page.locator('.research-library-row').first().getByRole('button',{name:'删除',exact:true}).click();await page.locator('#removeSavedCancel').click();assert.equal((await rpc('research_boot')).papers.length,2);
  await page.locator('.research-library-row').first().getByRole('button',{name:'删除',exact:true}).click();await page.locator('#removeSavedConfirm').click();await page.waitForFunction(()=>document.querySelectorAll('[data-research-paper]').length===1);assert.equal((await page.locator('#researchImportResult').textContent()).trim(),'');
  await page.evaluate(()=>fetch('/test/restart',{method:'POST',body:'{}'}));await page.reload();await page.waitForFunction(()=>document.querySelector('.gx-footnote').textContent.includes('模型已接入'));await page.locator('#btnResearch').click();await page.waitForFunction(()=>document.querySelectorAll('[data-research-paper]').length===1);
  await page.locator('[data-research-tab=reports]').click();await page.getByRole('button',{name:/^论文精读 ·/}).click();await page.getByRole('button',{name:'打开已生成的 Word',exact:true}).waitFor();
  await page.locator('#researchKeepReport').click();await page.waitForFunction(()=>document.getElementById('researchKeepReport').textContent==='取消永久保留');
  await page.locator('#researchRetention').selectOption('90');await page.locator('#researchRetentionSave').click();await page.waitForFunction(()=>document.getElementById('researchRetentionStatus').textContent.includes('90 天'));
  assert.equal((await rpc('research_boot')).retention.days,90);
  await page.locator('#researchCleanup').click();await page.locator('#removeSavedCancel').click();
  await page.locator('#researchCleanup').click();await page.locator('#removeSavedConfirm').click();
  await page.evaluate(()=>fetch('/test/restart',{method:'POST',body:'{}'}));await page.reload();await page.waitForFunction(()=>document.querySelector('.gx-footnote').textContent.includes('模型已接入'));await page.locator('#btnResearch').click();await page.locator('[data-research-tab=reports]').click();await page.getByRole('button',{name:/^论文精读 ·/}).click();await page.waitForFunction(()=>document.getElementById('researchKeepReport').textContent==='取消永久保留');
  assert.equal(await page.locator('#researchRetention').inputValue(),'90');
  await page.screenshot({path:path.join(root,'build/ui-review/research-retention.png')});
  await page.locator('[data-research-tab=discovery]').click();await page.locator('#researchRecommend').click();await page.waitForSelector('#researchSearchResults .research-summary-card');
  assert.equal(await page.locator('#researchSearchResults .research-summary-card').count(),2);
  assert.ok((await page.locator('#researchSearchResults').textContent()).includes('新论文摘要依据'));
  const recommendation=page.locator('#researchSearchResults .research-summary-card').filter({hasText:'GraphWidget comprehension'});
  await recommendation.getByRole('checkbox').check();await recommendation.getByRole('button',{name:'点赞',exact:true}).click();await page.waitForFunction(()=>document.querySelector('#researchSearchResults button[aria-pressed=true]'));
  assert.equal(await page.locator('[data-arxiv-id="2601.00001v1"]').isChecked(),true);
  const clicks=()=>page.evaluate(async()=>{const r=await window.pywebview.api.research_recommend(true);return r.items.find(i=>i.id==='2601.00001v1').clicks;});
  await recommendation.getByRole('button',{name:'arXiv 页面',exact:true}).click();await waitForResult(clicks,n=>n===1);
  await page.screenshot({path:path.join(root,'build/ui-review/research-recommendations.png')});
  const ranked=await rpc('research_recommend',true);assert.equal(ranked.items.find(i=>i.id==='2601.00001v1').feedback,1);assert.equal(ranked.items.find(i=>i.id==='2601.00001v1').clicks,1);
  await recommendation.getByRole('button',{name:'GitHub：test/graph-widget',exact:true}).click();await waitForResult(clicks,n=>n===2);
  await page.evaluate(()=>fetch('/test/restart',{method:'POST',body:'{}'}));const persisted=await rpc('research_recommend',true);assert.equal(persisted.items.find(i=>i.id==='2601.00001v1').feedback,1);
  await page.reload();await page.waitForFunction(()=>document.querySelector('.gx-footnote').textContent.includes('模型已接入'));await page.locator('#btnResearch').click();await page.locator('[data-research-tab=discovery]').click();await page.waitForSelector('#researchWeeklyResults .research-summary-card');
  assert.ok((await page.locator('#researchWeeklyResults').textContent()).includes('社区赞数 42'));
  await page.locator('#researchSearchText').fill('agent');await page.locator('#researchSearch').click();await page.waitForFunction(()=>document.getElementById('researchSearchStatus').textContent.includes('fixture SSL EOF'));assert.equal(await page.locator('#researchSearch').isEnabled(),true);
  await page.screenshot({path:path.join(root,'build/ui-review/research-weekly.png')});
  const fixture=await (await fetch(url+'/fixture')).json();const scan=await rpc('paper_import',fixture.scan,true);assert.equal(scan.ok,true,JSON.stringify(scan));assert.deepEqual(scan.ocr_pages,[1]);
  await page.locator('[data-research-tab=library]').click();await page.locator('#researchRefresh').click();await page.waitForFunction(()=>document.getElementById('researchLibrary').textContent.includes('OCR 1 页'));
  await page.locator('.research-library-row').filter({hasText:'Scanned-OCR'}).getByRole('button',{name:'阅读',exact:true}).click();await page.waitForFunction(()=>document.getElementById('paperWarnings').textContent.includes('已自动 OCR 1 页'));
  await page.screenshot({path:path.join(root,'build/ui-review/research-ocr.png')});
  await page.locator('#maskPapers [data-close=maskPapers]').click();await page.locator('#btnResearch').click();await page.locator('[data-research-tab=library]').click();
  const v1=await rpc('paper_import',fixture.v1,true),v2=await rpc('paper_import',fixture.v2,true);assert.equal(v1.ok,true);assert.equal(v2.ok,true);
  await page.locator('#researchRefresh').click();await page.waitForFunction(()=>document.getElementById('researchVersions').textContent.includes('建议保留新版'));
  await page.screenshot({path:path.join(root,'build/ui-review/research-versions.png')});
  const versionCard=page.locator('#researchVersions section').filter({hasText:'v2 的版本号最高'});
  await versionCard.getByRole('button',{name:'全部保留',exact:true}).click();await page.waitForFunction(()=>!document.getElementById('researchVersions').textContent.includes('v2 的版本号最高'));
  await page.locator('#researchCheckVersions').click();await versionCard.getByRole('button',{name:'保留此版本',exact:true}).last().click();await page.locator('#removeSavedCancel').click();assert.equal((await rpc('papers_list')).items.some(p=>p.id===v1.id),true);
  const chosen=versionCard.locator('.research-actions').filter({hasText:'2601.01234v2'});await chosen.getByRole('button',{name:'保留此版本',exact:true}).click();await page.locator('#removeSavedConfirm').click();await page.waitForFunction(id=>!document.querySelector('[data-research-paper="'+id+'"]'),v1.id);
  assert.equal((await page.locator('#researchImportResult').textContent()).trim(),'');assert.equal(await page.locator('[data-research-paper="'+v2.id+'"]').count(),1);
  await page.locator('.research-library-row').filter({hasText:'2601.01234v2'}).getByRole('button',{name:'删除',exact:true}).click();await page.locator('#removeSavedConfirm').click();await page.waitForFunction(id=>!document.querySelector('[data-research-paper="'+id+'"]'),v2.id);assert.equal((await page.locator('#researchImportResult').textContent()).trim(),'');
  // Reload with a running task: a lost status response must never replay its submission.
  const boot=await rpc('research_boot'),reads=[],resumes=[],cancels=[];
  let active='existing-job',checkpoint=null;
  await page.route('**/bridge/research_boot',route=>route.fulfill({json:{...boot,active_job_id:active,checkpoints:checkpoint?[checkpoint]:[]}}));
  await page.route('**/bridge/research_resume',route=>{
   resumes.push(route.request().postDataJSON());active='resumed-'+resumes.length;
   return route.fulfill({json:{ok:true,job_id:active}});
  });
  await page.route('**/bridge/research_cancel',route=>{
   cancels.push(route.request().postDataJSON());return route.fulfill({json:{ok:true,msg:'正在取消'}});
  });
  await page.route('**/bridge/research_job',route=>{
   const [id]=route.request().postDataJSON();reads.push(id);
   if(reads.length===1)return route.abort();
   if(reads.length===2)return route.fulfill({json:{ok:false,msg:'暂时不可用'}});
   if(!cancels.length)return route.fulfill({json:{ok:true,job:{status:'running',progress:'正在处理',cache_hits:2}}});
   active='';const status=id==='existing-job'?'cancelled':'failed';
   checkpoint={id:'report-cp',label:'综述断点',status,done:1,total:3,used:2,error:status==='failed'?'生成失败':''};
   return route.fulfill({json:{ok:true,job:{status,error:checkpoint.error}}});
  });
  await page.reload();await page.waitForFunction(()=>document.getElementById('researchStatus').textContent.includes('自动重连'));
  await page.locator('#btnResearch').click();await page.locator('#researchStatus').filter({hasText:'2 秒后自动重连'}).waitFor();
  assert.deepEqual(reads,['existing-job','existing-job']);assert.deepEqual(resumes,[]);
  assert.ok(await page.locator('#researchImport').isDisabled());
  await page.locator('#researchReconnect').click();await page.locator('#researchStatus').filter({hasText:'缓存命中 2'}).waitFor();
  assert.ok(reads.every(id=>id==='existing-job'));await page.locator('#researchCancel').click();
  const cp=page.locator('#researchCheckpoints [data-checkpoint-id="report-cp"]');
  await cp.filter({hasText:'已取消'}).waitFor();assert.deepEqual(cancels,[['existing-job']]);
  await cp.getByText('继续',{exact:true}).click();await cp.filter({hasText:'生成失败'}).waitFor();
  assert.deepEqual(resumes,[['report-cp',false]]);assert.equal(reads.at(-1),'resumed-1');
  await cp.getByText('重新开始',{exact:true}).click();await page.locator('#removeSavedCancel').click();assert.equal(resumes.length,1);
  await cp.getByText('重新开始',{exact:true}).click();
  await Promise.all([
   page.waitForRequest(req=>req.url().endsWith('/bridge/research_job')&&req.postDataJSON()[0]==='resumed-2'),
   page.locator('#removeSavedConfirm').click()
  ]);
  await cp.filter({hasText:'生成失败'}).waitFor();assert.deepEqual(resumes,[['report-cp',false],['report-cp',true]]);
  assert.deepEqual(errors,[]);console.log('PASS: native research sidebar, batch PDF library, evidence comparison, PDF/DOCX export, CSV chart, report deletion/cancel, restart, task reconnection, checkpoint resume and narrow layouts.');
 }catch(error){if(page){await page.screenshot({path:path.join(root,'build/ui-review/research-failure.png')}).catch(()=>{});console.error((await page.locator('body').innerText()).slice(-2200));}throw error;}finally{
  if(browser)await browser.close();if(server.exitCode===null){const exited=once(server,'exit');if(url)await fetch(url+'/test/shutdown',{method:'POST',body:'{}'}).catch(()=>{});let timer;await Promise.race([exited,new Promise(resolve=>{timer=setTimeout(()=>{server.kill();resolve();},5000);})]);clearTimeout(timer);}
 }
})().catch(e=>{console.error(e);process.exitCode=1;});
