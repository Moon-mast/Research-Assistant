// Real isolated Bridge, loopback OpenAI-compatible fixture and headless Edge.
const assert=require('node:assert/strict');
const {spawn}=require('node:child_process');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require('playwright');
const root=path.resolve(__dirname,'..');
async function waitForResult(read,accept,timeout=12000){
  const until=Date.now()+timeout;
  do {
    const value=await read();
    if(accept(value))return value;
    await new Promise(resolve=>setTimeout(resolve,90));
  }while(Date.now()<until);
  throw Error('Timed out waiting for the isolated bridge result');
}
async function run(test,env={HARNESS_TEST_PAPERS:'1',HARNESS_TEST_READER:'1'},fixtureArgs=[]){
  fs.mkdirSync(path.join(root,'build/reader-tests'),{recursive:true});
  let browser,url,page,stderr='';
  const server=spawn(process.env.HARNESS_TEST_PYTHON||path.join(root,'.venv/Scripts/python.exe'),
    ['-I','-X','utf8','-B','examples/ui_bridge_fixture.py',...fixtureArgs],{cwd:root,windowsHide:true,env:{...process.env,...env,HARNESS_TEST_STANDALONE:'1',HARNESS_TEST_LOOPBACK_ONLY:'1'},stdio:['ignore','pipe','pipe']});
  server.stderr.on('data',b=>stderr+=b);
  try{
    url=await new Promise((resolve,reject)=>{
      let output='';server.stdout.on('data',b=>{output+=b;try{resolve(JSON.parse(output.trim()).url);}catch{}});
      server.once('error',reject);server.once('exit',()=>reject(Error(stderr)));
    });
    browser=await chromium.launch({channel:'msedge',headless:true});
    page=await browser.newPage({viewport:{width:1480,height:918},permissions:['clipboard-read','clipboard-write']});
    page.setDefaultTimeout(10000);
    const errors=[];
    page.on('pageerror',e=>{errors.push(e.message);console.error(e.message);});
    const rpc=(method,...args)=>page.evaluate(([m,args])=>window.pywebview.api[m](...args),[method,args]);
    const id=key=>page.locator('#'+key);
    const open=async()=>{
      await id('btnPapers').click();await id('paperImport').click();await id('paperReadMode').click();
      await id('paperBody').waitFor();
    };
    const select=async value=>page.evaluate(value=>{
      const body=document.getElementById('paperBody');
      const start=body.textContent.indexOf(value),end=start+value.length;
      if(start<0)throw Error('Missing source '+value);
      const iter=document.createTreeWalker(body,NodeFilter.SHOW_TEXT);
      let n,i=0;const r=document.createRange();
      while(n=iter.nextNode()){
        if(i<=start&&start<i+n.length)r.setStart(n,start-i);
        if(i<end&&end<=i+n.length){r.setEnd(n,end-i);break;}i+=n.length;
      }
      const s=window.getSelection();s.removeAllRanges();s.addRange(r);
      document.dispatchEvent(new Event('selectionchange'));
    },value);
    await page.goto(url);
    await page.waitForFunction(()=>document.querySelector('.gx-footnote').textContent.includes('模型已接入'));
    await test({page,rpc,id,open,select,root,url});
    assert.deepEqual(errors,[]);
  }catch(e){
    if(page){
      console.error(await page.locator('#maskPapers.open,#maskResearch.open').innerText({timeout:1000}).then(t=>t.slice(-1100)).catch(()=>''));
      await page.screenshot({path:path.join(root,'build/reader-tests/failure.png')}).catch(()=>{});
    }
    console.error(stderr);
    throw e;
  }finally{
    if(browser)await browser.close();
    if(url)await fetch(url+'/test/shutdown',{method:'POST',body:'{}'}).catch(()=>{});
    if(server.exitCode===null)await new Promise(resolve=>{const t=setTimeout(()=>{server.kill();resolve();},fixtureArgs.length?20000:3500);server.once('exit',()=>{clearTimeout(t);resolve();});});
    if(fixtureArgs.length)assert.equal(server.exitCode,0,stderr);
  }
}
module.exports={run,waitForResult};
