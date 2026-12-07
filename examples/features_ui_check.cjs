const assert=require('node:assert/strict');
const {spawn}=require('node:child_process');
const {once}=require('node:events');
const path=require('node:path');
const {chromium}=require('playwright');
(async()=>{
 const root=path.resolve(__dirname,'..');let browser,url,page,stderr='';
 const server=spawn((process.env.HARNESS_TEST_PYTHON||path.join(root,'.venv/Scripts/python.exe')),['-X','utf8','-B','examples/ui_bridge_fixture.py'],{cwd:root,windowsHide:true,env:{...process.env,HARNESS_TEST_CODEX:'1'},stdio:['ignore','pipe','pipe']});
 server.stderr.on('data',b=>stderr+=b);
 try{
  url=await new Promise((resolve,reject)=>{let output='';server.stdout.on('data',b=>{output+=b;try{resolve(JSON.parse(output.trim()).url);}catch{}});server.once('exit',()=>reject(Error(stderr)));});
  const fixture=await fetch(url+'/fixture').then(r=>r.json());
  browser=await chromium.launch({channel:'msedge',headless:true});page=await browser.newPage({viewport:{width:1440,height:1000}});
  const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(()=>{window.pywebview={api:new Proxy({}, {get:(target,method)=>target[method]||((...args)=>fetch('/bridge/'+method,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(args)}).then(r=>r.json()))})};});
  const rpc=(method,...args)=>page.evaluate(([m,args])=>window.pywebview.api[m](...args),[method,args]);
  const waitBoot=()=>page.waitForFunction(()=>document.querySelector('.gx-footnote').textContent.includes('模型已接入'));
  await page.goto(url);await waitBoot();await rpc('set_folder',fixture.a);await page.reload();await waitBoot();
  await page.locator('#btnWorkspace').click();await page.locator('#workspaceFileTree button').filter({hasText:'sample.txt'}).click();
  await page.waitForFunction(()=>document.getElementById('fileEditor').value.includes('before'));
  await page.locator('#fileEditor').fill('workspace changed');await page.locator('#fileSave').click();
  assert.equal((await rpc('workspace_read','sample.txt')).text,'workspace changed');
  await page.locator('#sitePreview').click();await page.frameLocator('#artifactPreview').getByText('Local preview fixture').waitFor();
  await page.locator('#sitePreviewStop').click();await page.locator('[data-close=maskWorkspace]').click();
  await page.locator('#btnAttach').click();await page.waitForSelector('.attachment-chip');assert.ok((await page.locator('#attachmentChips').textContent()).includes('attachment.txt'));await page.locator('.attachment-chip button[title="移除附件"]').click();
  await page.locator('#composerEngine').click();await page.locator('#codexConnect').click();
  await page.waitForFunction(()=>document.getElementById('codexStatus').textContent.includes('引擎已连接'));
  await page.waitForFunction(()=>[...document.getElementById('codexModel').options].some(o=>o.value==='fixture-model'));
  await page.locator('#codexModel').selectOption('fixture-model');await page.locator('#defaultEngine').selectOption('codex');await page.locator('#codexUseNew').click();
  await page.waitForFunction(()=>document.body.classList.contains('codex-session')&&!document.getElementById('maskSettings').classList.contains('open'));
  await page.locator('#input').fill('slow first');await page.locator('#btnSend').click();await page.locator('#btnStop').waitFor();
  const first=(await rpc('conversation_list')).active_id;
  await page.locator('#btnNew').click();await page.waitForFunction(()=>document.querySelector('#chat .welcome'));
  await page.locator('#input').fill('approval second');await page.locator('#btnSend').click();
  await page.locator('#maskCodexRequest.open').waitFor();assert.ok((await page.locator('#codexRequestDetails').textContent()).includes('echo approved'));
  await page.locator('#codexRequestAccept').click();await page.waitForFunction(()=>document.getElementById('chat').textContent.includes('Fixture answer: approval second'));
  await page.waitForFunction(()=>!document.getElementById('btnSend').disabled);
  await page.locator(`.thread-row[data-id="${first}"] .thread-open`).click();
  await page.waitForFunction(()=>document.querySelector('.page-title').textContent==='slow first');
  // A new slow turn provides a deterministic stop target after the earlier parallel turn finished.
  await page.waitForFunction(()=>!document.getElementById('btnSend').disabled);
  await page.locator('#input').fill('slow stop target');await page.locator('#btnSend').click();await page.locator('#btnStop').click();
  await page.waitForFunction(()=>!document.getElementById('btnSend').disabled);
  assert.equal((await rpc('conversation_view',first)).conversation.status,'interrupted');
  await page.locator('#btnWorkspace').click();await page.locator('[data-workspace-tab=terminal]').click();
  await page.locator('#terminalCommand').fill('echo fixture');await page.locator('#terminalRun').click();await page.waitForFunction(()=>document.getElementById('terminalOutput').textContent.includes('terminal fixture'));
  await page.locator('[data-workspace-tab=plan]').click();await page.locator('#goalObjective').fill('Finish fixture goal');await page.locator('#goalSet').click();await page.waitForFunction(()=>document.getElementById('goalInfo').textContent.includes('Finish fixture goal'));
  await page.locator('[data-close=maskWorkspace]').click();await page.locator('#btnMore').click();await page.locator('#openSchedules').click();
  await page.locator('#scheduleForm summary').click();await page.locator('#scheduleTitle').fill('Scheduled fixture');await page.locator('#schedulePrompt').fill('scheduled work');await page.locator('#scheduleSave').click();
  await page.waitForFunction(()=>document.getElementById('scheduleList').textContent.includes('Scheduled fixture'));await page.locator('.run-job').click();
  await page.waitForFunction(async()=>{const r=await window.pywebview.api.schedules_list();return r.items[0]?.last_status==='completed';});
  await page.locator('[data-close=maskSchedules]').click();await page.locator('#btnMore').click();await page.locator('#openNotifications').click();await page.waitForFunction(()=>document.getElementById('notificationsList').textContent.includes('Scheduled fixture'));
  await page.locator('[data-close=maskNotifications]').click();await page.locator('#btnMore').click();await page.locator('#openMedia').click();
  await page.locator('#imageModel').fill('fixture-image');await page.locator('#imagePrompt').fill('test');await page.locator('#imageGenerate').click();await page.waitForFunction(()=>document.getElementById('generatedImage').naturalWidth>0);
  await page.locator('#speechModel').fill('fixture-speech');await page.locator('#speechText').fill('hello');await page.locator('#speakGenerate').click();await page.waitForFunction(()=>document.getElementById('generatedAudio').src.startsWith('data:audio/'));
  await page.locator('[data-close=maskMedia]').click();await page.locator('#btnMore').click();await page.locator('#openCapabilities').click();await page.waitForFunction(()=>document.getElementById('capabilitiesList').textContent.includes('未在本地实现'));
  await page.locator('[data-close=maskCapabilities]').click();
  await page.evaluate(()=>{window.pywebview.api.pull=(function(original){let sent=false;return async()=>{const r=await original();if(!sent){sent=true;r.events.push({kind:'ai',text:'# Heading\n\n**bold**\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\n```python\nprint(42)\n```\n\n<img src="https://invalid.example/no-fetch" onerror="window.XSS=1">\n[bad](javascript:alert(1))'});}return r;};})(window.pywebview.api.pull);});
  await page.waitForSelector('#chat h1');assert.equal(await page.locator('#chat table').count(),1);assert.equal(await page.locator('#chat .code-copy').count(),1);assert.equal(await page.locator('#chat img').count(),0);assert.equal(await page.evaluate(()=>window.XSS||0),0);
  await page.screenshot({path:path.join(root,'build/ui-review/codex-features.png')});assert.deepEqual(errors,[]);
  console.log('PASS: real bridge UI + stdio Codex fixture — files/preview, attachments, engine selection, parallel streaming, approvals, stop, terminal, goals, schedules, notifications, media and sanitized Markdown.');
 }catch(error){if(page){await page.screenshot({path:path.join(root,'build/ui-review/features-failure.png')}).catch(()=>{});console.error((await page.locator('body').innerText()).slice(-1800));console.error(JSON.stringify(await page.evaluate(async()=>({notifications:await window.pywebview.api.notifications_list(),schedules:await window.pywebview.api.schedules_list(),threads:await window.pywebview.api.conversation_list(),status:await window.pywebview.api.codex_status()})),null,2)); }throw error;}finally{
  if(browser)await browser.close();
  if(server.exitCode===null){const exited=once(server,'exit');if(url)await fetch(url+'/test/shutdown',{method:'POST',body:'{}'}).catch(()=>{});let timer;await Promise.race([exited,new Promise(resolve=>{timer=setTimeout(()=>{server.kill();resolve();},5000);})]);clearTimeout(timer);}
 }
})().catch(e=>{console.error(e);process.exitCode=1;});
