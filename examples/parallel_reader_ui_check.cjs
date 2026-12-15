const {run}=require('./reader_test_helper.cjs');
const assert=require('node:assert/strict');
const path=require('node:path');
run(async({page,rpc,id,open,select,root})=>{
  const sent=[];
  page.on('request',r=>{if(r.url().endsWith('/bridge/paper_read'))sent.push(r.postDataJSON());});
  await open();
  await id('paperTextPage').fill('4');await id('paperTextGo').click();
  const source=await id('paperBody').textContent();
  await select('Attention');await id('readTerms').click();
  assert.equal(await id('readTermEn').inputValue(),'Attention');
  await id('readTermZh').fill('注意力');await id('readTermSave').click();
  await page.locator('.read-term').filter({hasText:'注意力'}).waitFor();
  await id('readTermsDone').click();await id('readParallel').click();
  await id('readCache').filter({hasText:'0/36'}).waitFor();
  assert.equal(sent.length,0);assert.equal(await id('paperBody').textContent(),source);
  await id('readTranslatePage').click();
  await id('readCache').filter({hasText:'36/36'}).waitFor();
  assert.equal(sent.length,1);assert.ok(await id('readTranslatePage').isDisabled());
  assert.match(await id('readTranslated').textContent(),/注意力/);
  await id('readReviewNext').filter({hasText:'1 段需复核'}).click();
  const warning=page.locator('#readTranslated .read-verification');
  assert.match(await warning.innerText(),/75/);
  assert.match(await warning.innerText(),/25/);
  assert.ok(await warning.evaluate(n=>n.parentElement===document.activeElement));
  assert.equal(sent.length,1);
  const scroll=async (key,index,match=true)=>{
    const to=key==='paperBody'?'readTranslated':'paperBody';
    const prev=await id(to).evaluate(el=>el.scrollTop);
    await id(key).evaluate((el,i)=>{el.scrollTop=el.children[i].offsetTop;},index);
    if(match){
      await page.waitForFunction(([key,i])=>{
        const el=document.getElementById(key);return Math.abs(el.scrollTop-el.children[i].offsetTop)<2;
      },[to,index]);
      await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
      assert.ok(await id(key).evaluate((el,i)=>Math.abs(el.scrollTop-el.children[i].offsetTop)<2,index));
    }else {
      await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
      assert.equal(await id(to).evaluate(el=>el.scrollTop),prev);
    }
  };
  await scroll('paperBody',6);await scroll('readTranslated',12);await scroll('paperBody',2);
  await id('readSync').uncheck();await scroll('readTranslated',16,false);
  await id('readSync').check();await scroll('paperBody',8);
  await page.screenshot({path:path.join(root,'build/reader-tests/parallel.png')});
  await id('paperPrev').click();await id('readCache').filter({hasText:'0/'}).waitFor();
  await id('paperNext').click();await id('readCache').filter({hasText:'36/36'}).waitFor();
  await id('readTarget').selectOption('English');await id('readCache').filter({hasText:'0/36'}).waitFor();
  assert.ok(await id('readReviewNext').isHidden());
  await id('readTarget').selectOption('中文');await id('readCache').filter({hasText:'36/36'}).waitFor();
  assert.equal(sent.length,1);
  await id('readTerms').click();await page.locator('.read-term').getByText('编辑').click();
  await id('readTermZh').fill('注意机制');await id('readTermSave').click();await id('readCache').filter({hasText:'0/36'}).waitFor();
  await id('readTermsDone').click();await id('readTranslatePage').click();
  await id('readCache').filter({hasText:'36/36'}).waitFor();
  assert.match(await id('readTranslated').textContent(),/注意机制/);
  assert.equal((await rpc('paper_glossary')).terms[0].zh,'注意机制');
  await page.setViewportSize({width:420,height:820});
  await scroll('readTranslated',10);await scroll('paperBody',3);
  assert.ok(await page.locator('#maskPapers .gx-panel').evaluate(el=>el.scrollWidth<=el.clientWidth+1));
  await id('readHistory').click();await id('readClear').click();await id('removeSavedConfirm').click();
  await id('readCache').filter({hasText:'0/36'}).waitFor();
  assert.equal(sent.length,2);
  console.log('PASS parallel columns: both directions, pause, cache, language, glossary edits, mobile, private clearing');
},{HARNESS_TEST_PAPERS:'1',HARNESS_TEST_READER:'1',HARNESS_TEST_PARALLEL:'1'}).catch(e=>{console.error(e);process.exitCode=1;});
