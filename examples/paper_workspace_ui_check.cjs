const assert=require('node:assert/strict');
const {spawn}=require('node:child_process');
const {once}=require('node:events');
const path=require('node:path');
const {chromium}=require('playwright');
(async()=>{
 const root=path.resolve(__dirname,'..');let browser,url,page,stderr='';
 const server=spawn(path.join(root,'.venv/Scripts/python.exe'),['-X','utf8','-B','examples/ui_bridge_fixture.py'],{cwd:root,windowsHide:true,env:{...process.env,HARNESS_TEST_PAPERS:'1'},stdio:['ignore','pipe','pipe']});server.stderr.on('data',b=>stderr+=b);
 try{
  url=await new Promise((resolve,reject)=>{let output='';server.stdout.on('data',b=>{output+=b;try{resolve(JSON.parse(output.trim()).url);}catch{}});server.once('exit',()=>reject(Error(stderr)));});
  browser=await chromium.launch({channel:'msedge',headless:true});page=await browser.newPage({viewport:{width:1707,height:1000}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(()=>{window.pywebview={api:new Proxy({}, {get:(_,method)=>(...args)=>fetch('/bridge/'+method,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(args)}).then(r=>r.json())})};});
  const rpc=(method,...args)=>page.evaluate(([m,args])=>window.pywebview.api[m](...args),[method,args]);
  await page.goto(url);await page.waitForFunction(()=>document.querySelector('.gx-footnote').textContent.includes('模型已接入'));await page.locator('#btnPapers').click();await page.locator('#paperImport').click();
  await page.waitForFunction(()=>document.getElementById('paperTitle').textContent==='GraphWidget');
  const id=(await rpc('papers_list')).items[0].id;
  await page.locator('#paperGenerate').click();await page.waitForSelector('[data-paper-node]');
  await page.waitForFunction(()=>document.getElementById('paperSummary').textContent.includes('GraphWidget'));
  assert.equal(await page.locator('[data-paper-node]').count(),2);assert.equal(await page.locator('[data-paper-edge]').count(),1);
  await page.locator('[data-paper-edge]').first().focus();await page.locator('[data-paper-edge]').first().press('Enter');await page.waitForFunction(()=>document.getElementById('paperSelection').textContent.includes('方法接受实验评估'));
  await page.locator('[data-paper-node]').first().click();await page.locator('#paperSelection .paper-evidence-link').first().click();
  await page.waitForSelector('#paperEvidence mark');assert.ok((await page.locator('#paperEvidence mark').textContent()).includes('GraphWidget'));
  assert.ok((await page.locator('#paperPdf').getAttribute('src')).includes('#page=1'));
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
  await page.locator('#paperDeleteGraph').click();await page.locator('#maskRemoveSaved.open').waitFor();await page.locator('#removeSavedCancel').click();
  assert.ok((await rpc('paper_open',id)).paper.graph);
  await page.locator('#paperDeleteGraph').click();await page.locator('#removeSavedConfirm').click();
  await page.waitForFunction(()=>document.getElementById('paperDeleteGraph').disabled&&!document.querySelector('[data-paper-node]'));
  assert.equal((await rpc('paper_open',id)).paper.graph,null);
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
