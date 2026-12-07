const assert=require('node:assert/strict');
const {spawn}=require('node:child_process');
const {once}=require('node:events');
const path=require('node:path');
const {chromium}=require('playwright');
(async()=>{
 const root=path.resolve(__dirname,'..');let browser,url,stderr='';
 const server=spawn(path.join(root,'.venv/Scripts/python.exe'),['-X','utf8','-B','examples/ui_bridge_fixture.py'],{cwd:root,windowsHide:true,stdio:['ignore','pipe','pipe']});
 server.stderr.on('data',b=>stderr+=b);
 try{
  url=await new Promise((resolve,reject)=>{let output='';server.stdout.on('data',b=>{output+=b;try{resolve(JSON.parse(output.trim()).url);}catch{}});server.once('exit',()=>reject(Error(stderr)));});
  const fixture=await fetch(url+'/fixture').then(r=>r.json());
  browser=await chromium.launch({channel:'msedge',headless:true});const page=await browser.newPage({viewport:{width:1440,height:960}});
  const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(()=>{window.pywebview={api:new Proxy({}, {get:(_,method)=>(...args)=>fetch('/bridge/'+method,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(args)}).then(r=>r.json())})};});
  const rpc=(method,...args)=>page.evaluate(([m,args])=>window.pywebview.api[m](...args),[method,args]);
  await page.goto(url);await page.waitForSelector('.welcome');await rpc('set_folder',fixture.a);await page.reload();await page.waitForSelector('.welcome');
  await page.locator('#input').fill('stream proof — incremental output');await page.locator('#btnSend').click();
  await page.waitForFunction(()=>document.querySelector('#chat .streaming .gx-txt')?.textContent.length>0&&document.getElementById('btnSend').disabled);
  const partial=await page.locator('#chat .streaming .gx-txt').textContent();assert.ok(!partial.includes('user_turns=1'));
  await page.waitForFunction(()=>!document.getElementById('btnSend').disabled&&document.getElementById('chat').textContent.includes('user_turns=1'));
  assert.equal(await page.locator('#chat .gx-row.ai').count(),1);
  const archived=(await rpc('conversation_list')).active_id;
  for(const mode of ['auto','full','request']){
   await page.locator('#quickAccess').selectOption(mode);
   await page.waitForFunction(mode=>window.pywebview.api.boot().then(r=>r.preferences.access_mode===mode),mode);
  }
  await page.locator('#headerArchive').click();await page.waitForFunction(()=>document.querySelector('#chat .welcome'));
  await rpc('set_folder',fixture.b);await page.reload();await page.waitForSelector('.welcome');
  const kept=(await rpc('conversation_list')).active_id;
  await page.locator('#btnArchived').click();await page.locator('#archiveCleanupOpen').click();
  await page.locator('#maskArchiveCleanup.open').waitFor();assert.ok((await page.locator('#archiveCleanupCounts').textContent()).includes('1 段对话'));
  assert.equal((await rpc('conversation_view',archived)).ok,true);
  await page.locator('#archiveCleanupConfirm').click();await page.locator('#maskArchived.open').waitFor();
  await page.waitForFunction(()=>document.getElementById('archiveList').textContent.includes('暂无'));
  assert.equal((await rpc('conversation_view',archived)).ok,false);
  assert.equal((await rpc('conversation_view',kept)).ok,true);
  assert.deepEqual(errors,[]);
  await page.screenshot({path:path.join(root,'build/ui-review/stream-access-cleanup.png')});
  console.log('PASS: real SSE visible before completion; no duplicate answer; three permission modes; preview-before-delete archive cleanup preserves active chat.');
 }finally{
  if(browser)await browser.close();if(server.exitCode===null){const exited=once(server,'exit');if(url)await fetch(url+'/test/shutdown',{method:'POST',body:'{}'}).catch(()=>{});let timer;await Promise.race([exited,new Promise(resolve=>{timer=setTimeout(()=>{server.kill();resolve();},5000);})]);clearTimeout(timer);}
 }
})().catch(e=>{console.error(e);process.exitCode=1;});
