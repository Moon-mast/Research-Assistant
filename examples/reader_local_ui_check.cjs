/* Opt-in integration check against the trusted 1.5B bundle and public contest PDF. */
const assert=require('node:assert/strict');
const {run}=require('./reader_test_helper.cjs');
const fs=require('node:fs');
const path=require('node:path');
const crypto=require('node:crypto');
const [modelDir,sampleDir]=process.argv.slice(2);
if(!modelDir||!sampleDir)throw Error('Expected a model directory and a public sample directory');
const file=path.join(sampleDir,'1706.03762v1.pdf');
const digest=()=>crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
const initial=digest();
run(async({page,id,rpc,open,select,root})=>{
  page.setDefaultTimeout(75000);
  const question='论文中训练使用了多少块 GPU？型号是什么？';
  const jobs=[];
  page.on('response',async r=>{
    if(r.url().endsWith('/bridge/paper_read')||r.url().endsWith('/bridge/research_run')){
      const result=await r.json().catch(()=>null);if(result?.job_id)jobs.push(result.job_id);
    }
  });
  await open();
  await id('paperTextPage').fill('7');await id('paperTextGo').click();
  assert.match(await id('paperPdf').getAttribute('src'),/\?readerPage=7#page=7&/);
  const source='We trained our models on one machine with 8 NVIDIA P100 GPUs.';
  await id('paperBody').filter({hasText:source}).waitFor();
  await select(source);
  await id('readAssist').filter({hasText:'paper-assistant-1.5b'}).waitFor();
  await id('readTranslate').click();
  await page.locator('#readLog article p').first().filter({hasText:/P100/}).waitFor();
  await id('readPrompt').fill(question);await id('readAsk').click();
  const result=page.locator('#readLog article').nth(1).locator('p').first();
  await result.waitFor();
  assert.match(await result.textContent(),/8/);assert.match(await result.textContent(),/P100/i);
  await page.waitForFunction(()=>{
    const body=document.getElementById('paperBody').getBoundingClientRect();
    const r=Array.from(CSS.highlights.get('reader-source')||[])[0]?.getBoundingClientRect();
    return r && r.top>=body.top && r.top<body.bottom;
  });
  await page.screenshot({path:path.join(root,'build/reader-tests/local-selection.png')});
  await id('readTranslate').click();
  await page.locator('#readLog article').nth(2).waitFor();
  assert.equal((await rpc('paper_job',jobs[2])).job.model_requests,0);
  await page.locator('[data-close="maskPapers"]').click();
  await id('btnResearch').click();
  const paper=page.locator('[data-research-paper]').first();await paper.waitFor();await paper.check();
  await id('researchToTasks').click();await id('researchWorkflow').selectOption('qa');
  await id('researchQuestion').fill(question);
  await id('researchFirst').fill('7');await id('researchLast').fill('7');
  await id('researchEstimate').click();
  await id('researchPreview').filter({hasText:'BM25'}).waitFor();
  assert.equal(jobs.length,3);
  await id('researchRun').click();
  await id('researchReportTitle').filter({hasText:'论文问答'}).waitFor();
  const job=(await rpc('research_job',jobs[3])).job;
  const {report}=await rpc('research_report_open',job.result.report_id);
  const answer=report.sections.flatMap(s=>s.paragraphs.map(p=>p.text)).join('\n');
  assert.match(answer,/P100/i);assert.match(answer,/8/);
  assert.ok(report.citations.some(c=>c.page===7&&c.quote.includes('P100')));
  await id('researchVerify').click();await id('researchAudit').filter({hasText:'已在库内定位'}).waitFor();
  await page.screenshot({path:path.join(root,'build/reader-tests/local-evidence.png')});
  assert.equal(digest(),initial);
  console.log('PASS Edge, public page 7, real isolated CPU model: translate, two-part answer, free cache hit, retrieval, citations and recheck.');
},{HARNESS_TEST_PAPERS:'1',HARNESS_TEST_READER:'',HARNESS_TEST_RESEARCH:''},
  ['--local-reader-check',path.resolve(modelDir),path.resolve(sampleDir)]).catch(e=>{console.error(e);process.exitCode=1;});
