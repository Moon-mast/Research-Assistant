/* Offline research acceptance checks. No app data folder or remote API is needed. */
'use strict';
const fs=require('node:fs');
const path=require('node:path');
const assert=require('node:assert/strict');
const {spawnSync}=require('node:child_process');
const {Script}=require('node:vm');
const root=path.resolve(__dirname,'..');
const read=file=>fs.readFileSync(path.join(root,'assets',file),'utf8').replaceAll('\r\n','\n');
const html=read('assistant_ui.html');
const sources={
  'vendor-marked':'vendor/marked.umd.js','vendor-purify':'vendor/purify.min.js',
  'paper-reader-script':'paper_reader.js','paper-workspace-script':'paper_workspace.js',
  'reader-tools-script':'reader_tools.js','parallel-reader-script':'parallel_reader.js',
  'reference-tools-script':'reference_tools.js','chart-versions-script':'chart_versions.js','research-radar-script':'research_radar.js',
  'layout-reader-script':'layout_reader.js','research-network-script':'research_network.js',
  'research-workspace-script':'research_workspace.js'
};
for(const [id,name] of Object.entries(sources)){
  const code=read(name);
  new Script(code,{filename:name});
  const parts=html.split('<script id="'+id+'">\n');
  assert.equal(parts.length,2,'Missing or repeated script '+name);
  const actual=parts[1].split('\n</script>',1)[0];
  assert.ok(actual===code.replace(/<\/script/gi,'<\\/script'),'Out-of-date '+name+' — run scripts/embed_ui_vendor.py');
}
console.log('PASS '+Object.keys(sources).length+' offline scripts match sources and parse.');
const suites=['paper_reading','parallel_reader','reader_layout','research_evidence','research_agents',
              'navigation','paper_workspace','research_workspace','multi_graph'];
const chosen=process.argv.length>2?process.argv.slice(2):suites;
for(const suite of chosen)assert.ok(suites.includes(suite),'Unknown suite '+suite);
const env={...process.env,PYTHONDONTWRITEBYTECODE:'1',PYTHONNOUSERSITE:'1',HARNESS_TEST_LOOPBACK_ONLY:'1'};
for(const name of Object.keys(env)){
  if((name.startsWith('HARNESS_TEST_')&&!['HARNESS_TEST_PYTHON','HARNESS_TEST_LOOPBACK_ONLY'].includes(name))||
      /^(?:LLM_|DEEPSEEK_|OPENAI_)/i.test(name))delete env[name];
}
fs.mkdirSync(path.join(root,'build/reader-tests'),{recursive:true});
const failed=[];
for(const suite of chosen){
  const onlyNavigation=suite==='navigation';
  const script=onlyNavigation?'paper_workspace':suite;
  const run=spawnSync(process.execPath,['examples/'+script+'_ui_check.cjs'],{
    cwd:root,windowsHide:true,stdio:'inherit',env:{...env,HARNESS_TEST_READER:onlyNavigation?'1':''}
  });
  if(run.status!==0){failed.push(suite);if(run.error)console.error(run.error.message);}
}
console.log((chosen.length-failed.length)+'/'+chosen.length+' Edge suites passed.');
if(failed.length){console.error('Failed suites',failed);process.exitCode=1;}
