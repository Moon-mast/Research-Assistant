const assert=require('node:assert/strict');
const {spawn}=require('node:child_process');
const {once}=require('node:events');
const path=require('node:path');
const {chromium}=require('playwright');
(async()=>{
 const root=path.resolve(__dirname,'..');let browser,url,page,stderr='';
 const server=spawn(process.env.HARNESS_TEST_PYTHON||path.join(root,'.venv/Scripts/python.exe'),['-X','utf8','-B','examples/ui_bridge_fixture.py'],{cwd:root,windowsHide:true,env:{...process.env,HARNESS_TEST_PAPERS:'1'},stdio:['ignore','pipe','pipe']});server.stderr.on('data',b=>stderr+=b);
 try{
  url=await new Promise((resolve,reject)=>{let output='';server.stdout.on('data',b=>{output+=b;try{resolve(JSON.parse(output.trim()).url);}catch{}});server.once('exit',()=>reject(Error(stderr)));});
  browser=await chromium.launch({channel:'msedge',headless:true});page=await browser.newPage({viewport:{width:1707,height:1000}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(()=>{window.pywebview={api:new Proxy({}, {get:(_,method)=>(...args)=>fetch('/bridge/'+method,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(args)}).then(r=>r.json())})};});
  const rpc=(method,...args)=>page.evaluate(([m,args])=>window.pywebview.api[m](...args),[method,args]);
  await page.goto(url);await page.waitForFunction(()=>document.querySelector('.gx-footnote').textContent.includes('模型已接入'));await page.locator('#btnPapers').click();await page.locator('#paperImport').click();
  if(process.env.HARNESS_TEST_READER==='1'){
   await page.locator('#paperReadMode').click();
   const body=page.locator('#paperBody');
   assert.ok((await body.innerText()).includes('[99]'));
   assert.equal(await body.getByRole('button',{name:'[99]'}).count(),0);
   await page.locator('#paperOutline .read-heading').filter({hasText:'3.2.2 Multi-Head Attention'}).click();
   assert.equal(await body.locator('mark').textContent(),'3.2.2 Multi-Head Attention');
   await body.getByRole('button',{name:'[1]'}).click();
   assert.match(await body.locator('mark').textContent(),/Example Author/);
   assert.match(await page.locator('#paperPdf').getAttribute('src'),/#page=3&/);
   await page.locator('#paperBack').click();
   assert.equal(await page.locator('#paperTextPage').inputValue(),'2');
   assert.equal(await body.locator('.read-cite:focus').textContent(),'[1]');
   await page.setViewportSize({width:420,height:820});
   assert.ok(await page.locator('#maskPapers .gx-panel').evaluate(el=>el.scrollWidth<=el.clientWidth+1));
   assert.deepEqual(errors,[]);console.log('PASS: reader outline, linked citation, return and mobile width.');return;
  }
  await page.waitForFunction(()=>document.getElementById('paperTitle').textContent==='GraphWidget');
  const id=(await rpc('papers_list')).items[0].id;
  const reads=[],starts=[],resumes=[];
  page.on('request',r=>{if(r.url().endsWith('/bridge/paper_generate'))starts.push(r.postDataJSON());});
  await page.route('**/bridge/paper_job',route=>{
   reads.push(route.request().postDataJSON()[0]);
   if(reads.length===1)return route.abort();
   if(reads.length===2)return route.fulfill({json:{ok:false,msg:'连接中断'}});
   return route.continue();
  });
  await page.locator('#paperGenerate').click();
  await page.locator('#paperStatus').filter({hasText:'2 秒后自动重连'}).waitFor();
  assert.ok(await page.locator('#paperGenerate').isDisabled());assert.ok(await page.locator('#paperCancel').isEnabled());
  await page.locator('#paperReconnect').click();await page.waitForSelector('[data-paper-node]');
  assert.deepEqual(starts,[[id]]);assert.ok(reads.length>=3&&reads.every(x=>x===reads[0]));
  assert.ok(await page.locator('#paperReconnect').isHidden());
  await page.waitForFunction(()=>document.getElementById('paperSummary').textContent.includes('GraphWidget'));
  assert.equal(await page.locator('[data-paper-node]').count(),2);assert.equal(await page.locator('[data-paper-edge]').count(),1);
  await page.locator('[data-paper-edge]').first().focus();await page.locator('[data-paper-edge]').first().press('Enter');await page.waitForFunction(()=>document.getElementById('paperSelection').textContent.includes('方法接受实验评估'));
  await page.locator('[data-paper-node]').first().click();await page.locator('#paperSelection .paper-evidence-link').first().click();
  await page.waitForSelector('#paperEvidence mark');assert.ok((await page.locator('#paperEvidence mark').textContent()).includes('GraphWidget'));
  assert.ok((await page.locator('#paperPdf').getAttribute('src')).includes('#page=1'));
  await page.locator('[data-paper-node]').last().click();await page.locator('#paperSelection .paper-evidence-link').first().click();
  assert.equal(await page.locator('#paperPage').inputValue(),'2');
  assert.ok((await page.locator('#paperPdf').getAttribute('src')).includes('#page=2&'));
  assert.ok((await page.locator('#paperEvidence mark').textContent()).includes('Dataset A'));
  await page.locator('[data-paper-node]').first().click();
  await page.locator('[data-paper-tab=question]').click();await page.locator('#paperQuestion').fill('这个方法的依据是什么？');await page.locator('#paperAsk').click();
  await page.waitForFunction(()=>document.getElementById('paperAnswer').textContent.includes('[E1]'));
  await page.waitForSelector('#paperAnswerSources .paper-evidence-link');
  await page.locator('[data-paper-tab=details]').click();await page.locator('#paperSelection details summary').click();
  await page.locator('#paperEditLabel').fill('我的修正方法');await page.locator('#paperEditVerified').check();await page.locator('#paperEditSave').click();
  await page.waitForFunction(()=>document.getElementById('paperSelection').textContent.includes('我的修正方法'));
  assert.equal((await rpc('paper_open',id)).paper.graph.nodes[0].label,'我的修正方法');
  await page.locator('[data-paper-tab=summary]').click();await page.screenshot({path:path.join(root,'build/ui-review/paper-understanding.png')});
  for(const viewport of [{width:1120,height:780},{width:760,height:540},{width:480,height:640}]){
   await page.setViewportSize(viewport);const metrics=await page.locator('#maskPapers .gx-panel').evaluate(el=>({width:el.clientWidth,scroll:el.scrollWidth}));assert.ok(metrics.scroll<=metrics.width+2,JSON.stringify({viewport,metrics}));
  }
  await page.evaluate(()=>fetch('/test/restart',{method:'POST',body:'{}'}));await page.reload();await page.waitForFunction(()=>document.querySelector('.gx-footnote').textContent.includes('模型已接入'));await page.setViewportSize({width:1707,height:1000});await page.locator('#btnPapers').click();await page.locator('#paperLibrary').selectOption(id);
  await page.waitForFunction(()=>document.getElementById('paperGraph').textContent.includes('我的修正方法'));
  // Reopening the same paper should refresh the checkpoint but never replace edits implicitly.
  let checkpoint={id:'graph-cp',label:'理解图断点',done:1,total:2,used:1,status:'interrupted',error:''};
  await page.route('**/bridge/paper_open',async route=>{
   const response=await route.fetch(),data=await response.json();
   await route.fulfill({json:{...data,checkpoint}});
  });
  await page.route('**/bridge/research_resume',route=>{
   resumes.push(route.request().postDataJSON());return route.fulfill({json:{ok:true,job_id:'graph-recovery'}});
  });
  await page.route('**/bridge/paper_job',route=>{
   reads.push(route.request().postDataJSON()[0]);checkpoint={...checkpoint,status:'failed',error:'断点测试失败'};
   return route.fulfill({json:{ok:true,job:{action:'generate',status:'failed',error:checkpoint.error}}});
  });
  await page.locator('[data-close=maskPapers]').click();await page.locator('#btnPapers').click();
  const cp=page.locator('#paperCheckpoints [data-checkpoint-id="graph-cp"]');
  await cp.filter({hasText:'1/2'}).waitFor();assert.ok(await cp.getByText('继续',{exact:true}).isDisabled());
  assert.ok(await cp.getByText('重新开始',{exact:true}).isDisabled());assert.ok(await page.locator('#paperGenerate').isDisabled());
  await page.locator('#paperReplace').check();await cp.getByText('继续',{exact:true}).click();
  await cp.filter({hasText:'断点测试失败'}).waitFor();assert.equal(reads.at(-1),'graph-recovery');
  assert.deepEqual(resumes,[['graph-cp',false]]);assert.ok(!(await page.locator('#paperReplace').isChecked()));
  assert.ok((await page.locator('#paperGraph').textContent()).includes('我的修正方法'));
  checkpoint=null;
  await page.locator('#paperDeleteGraph').click();await page.locator('#maskRemoveSaved.open').waitFor();await page.locator('#removeSavedCancel').click();
  assert.ok((await rpc('paper_open',id)).paper.graph);
  await page.locator('#paperDeleteGraph').click();await page.locator('#removeSavedConfirm').click();
  await page.waitForFunction(()=>document.getElementById('paperDeleteGraph').disabled&&!document.querySelector('[data-paper-node]'));
  assert.equal((await rpc('paper_open',id)).paper.graph,null);
  checkpoint={id:'fresh-graph',label:'新理解图',status:'cancelled',done:0,total:2,used:1,error:''};
  await page.locator('[data-close=maskPapers]').click();await page.locator('#btnPapers').click();
  const restart=page.locator('[data-checkpoint-id="fresh-graph"]').getByText('重新开始',{exact:true});
  await restart.click();await page.locator('#removeSavedCancel').click();assert.equal(resumes.length,1);
  await restart.click();await page.locator('#removeSavedConfirm').click();
  await page.locator('[data-checkpoint-id="fresh-graph"]').filter({hasText:'断点测试失败'}).waitFor();
  assert.deepEqual(resumes,[['graph-cp',false],['fresh-graph',true]]);assert.deepEqual(starts,[[id]]);
  await page.unroute('**/bridge/paper_open');await page.unroute('**/bridge/paper_job');await page.unroute('**/bridge/research_resume');
  const pdf=(await rpc('paper_open',id)).pdf_url;assert.equal((await fetch(pdf)).status,200);
  await page.locator('[data-close=maskPapers]').click();
  assert.equal((await rpc('save_config',null,url+'/v1','fixture-model','fixture-api-test-key',null,false,true)).ok,true);
  await page.locator('#headerSettings').click();await page.locator('[data-tab=connection]').click();await page.locator('#clearSavedApi').click();
  await page.locator('#maskRemoveSaved.open').waitFor();await page.keyboard.press('Escape');
  assert.equal((await rpc('boot')).api_key_set,true);
  await page.locator('#clearSavedApi').click();await page.locator('#removeSavedConfirm').click();
  await page.waitForFunction(()=>document.querySelector('.gx-footnote').textContent.includes('待配置模型'));
  assert.equal(await page.locator('#base').inputValue(),'');assert.equal(await page.locator('#model').inputValue(),'');
  await page.evaluate(()=>fetch('/test/restart',{method:'POST',body:'{}'}));await page.reload();
  await page.waitForFunction(()=>document.querySelector('.gx-footnote').textContent.includes('待配置模型'));
  const final=await rpc('boot');assert.equal(final.api_key_set,false);assert.equal(final.has_engine,false);
  assert.equal((await rpc('paper_open',id)).paper.graph,null);
  await page.locator('#btnPapers').click();await page.locator('#paperLibrary').selectOption(id);
  await page.waitForFunction(()=>!document.getElementById('paperDelete').disabled);
  const deletePdf=(await rpc('paper_open',id)).pdf_url;
  await page.locator('#paperDelete').click();await page.locator('#maskRemoveSaved.open').waitFor();await page.locator('#removeSavedCancel').click();
  assert.equal((await rpc('papers_list')).items.length,1);
  await page.locator('#paperDelete').click();await page.locator('#removeSavedConfirm').click();
  await page.waitForFunction(()=>document.getElementById('paperStatus').textContent==='论文已删除');
  assert.equal((await rpc('paper_open',id)).ok,false);assert.equal((await rpc('papers_list')).items.length,0);
  assert.equal(await page.locator('#paperPdf').getAttribute('src'),'about:blank');assert.equal((await fetch(deletePdf)).status,404);
  await page.evaluate(()=>fetch('/test/restart',{method:'POST',body:'{}'}));await page.reload();
  await page.waitForFunction(()=>document.querySelector('.gx-footnote').textContent.includes('待配置模型'));
  assert.equal((await rpc('papers_list')).items.length,0);
  assert.deepEqual(errors,[]);console.log('PASS: real PDF + model HTTP API — import, summary/graph, node/edge selection, source highlight/PDF page link, streamed evidence QA, edit, restart, narrow layouts, confirmed graph/API/paper deletion, cleared PDF view and no deleted data revival after restart.');
 }catch(error){if(page){await page.screenshot({path:path.join(root,'build/ui-review/paper-failure.png')}).catch(()=>{});console.error((await page.locator('body').innerText()).slice(-2200));}throw error;}finally{
  if(browser)await browser.close();if(server.exitCode===null){const exited=once(server,'exit');if(url)await fetch(url+'/test/shutdown',{method:'POST',body:'{}'}).catch(()=>{});let timer;await Promise.race([exited,new Promise(resolve=>{timer=setTimeout(()=>{server.kill();resolve();},5000);})]);clearTimeout(timer);}
 }
})().catch(e=>{console.error(e);process.exitCode=1;});
