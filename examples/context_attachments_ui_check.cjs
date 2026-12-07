const assert=require('node:assert/strict');
const {spawn}=require('node:child_process');
const path=require('node:path');
const {chromium}=require('playwright');
(async()=>{
 const root=path.resolve(__dirname,'..');let browser,stderr='';
 const server=spawn(process.env.HARNESS_TEST_PYTHON||path.join(root,'.venv/Scripts/python.exe'),['-X','utf8','-B','examples/ui_bridge_fixture.py'],{cwd:root,windowsHide:true,stdio:['ignore','pipe','pipe']});server.stderr.on('data',b=>stderr+=b);
 try{
  const url=await new Promise((resolve,reject)=>{let output='';server.stdout.on('data',b=>{output+=b;try{resolve(JSON.parse(output.trim()).url);}catch{}});server.once('exit',()=>reject(Error(stderr)));});
  browser=await chromium.launch({channel:'msedge',headless:true});const page=await browser.newPage({viewport:{width:1120,height:780}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(()=>{window.pywebview={api:new Proxy({}, {get:(_,method)=>{
   if(method==='clipboard_write_text')return async text=>{window.copiedText=text;return {ok:true};};
   if(method==='clipboard_copy_attachment')return async id=>{window.copiedAttachment=id;return {ok:true};};
   if(method==='clipboard_paste')return async()=>({ok:true,text:'右键粘贴测试'});
   return (...args)=>fetch('/bridge/'+method,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(args)}).then(r=>r.json());
  }})};});
  const boot=()=>page.waitForFunction(()=>document.querySelector('.gx-footnote').textContent.includes('模型已接入'));
  await page.goto(url);await boot();await page.locator('#btnAttach').click();await page.waitForSelector('.attachment-chip');
  await page.locator('#input').fill('read source');await page.locator('#btnSend').click();await page.waitForSelector('#chat .message-attachment');
  await page.waitForFunction(()=>!document.getElementById('btnSend').disabled);
  assert.ok((await page.locator('#chat .gx-row.user').textContent()).includes('attachment.txt'));
  const card=await page.locator('#chat .message-attachment').boundingBox(),body=await page.locator('#chat .gx-row.user .gx-txt').boundingBox();assert.ok(card.y+card.height<=body.y,'attachment must be above message');
  await page.locator('#chat .gx-row.user .gx-txt').click({button:'right'});await page.getByRole('menuitem',{name:'复制整条消息',exact:true}).click();assert.equal(await page.evaluate(()=>window.copiedText),'read source');
  await page.locator('#input').click({button:'right'});await page.getByRole('menuitem',{name:'粘贴文本 / 文件 / 截图',exact:true}).click();await page.waitForFunction(()=>document.getElementById('input').value==='右键粘贴测试');
  await page.reload();await boot();assert.ok((await page.locator('#chat .message-attachment').textContent()).includes('attachment.txt'));
  await page.locator('#headerArchive').click();await page.waitForSelector('#chat .welcome');await page.locator('#btnArchived').click();await page.locator('.archive-row .view').first().click();await page.waitForSelector('#previewMessages .message-attachment');
  assert.ok((await page.locator('#previewMessages').textContent()).includes('attachment.txt'));assert.equal(await page.locator('#chat .welcome').count(),1);
  await page.evaluate(()=>fetch('/test/restart',{method:'POST',body:'{}'}));await page.reload();await boot();await page.locator('#btnArchived').click();await page.locator('.archive-row .view').first().click();await page.waitForSelector('#previewMessages .message-attachment');
  await page.locator('#previewMessages .message-attachment').click({button:'right'});await page.getByRole('menuitem',{name:'复制文件',exact:true}).click();assert.ok(await page.evaluate(()=>window.copiedAttachment));
  assert.deepEqual(errors,[]);console.log('PASS: native-style context menu, copy message/paste/copy file, attachment above message, reload, archive preview and backend restart');
 }finally{if(browser)await browser.close();server.kill();}
})().catch(e=>{console.error(e);process.exitCode=1;});
