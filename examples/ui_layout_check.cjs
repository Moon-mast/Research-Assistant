// 本地布局回归：需 Playwright 和已安装的 Microsoft Edge，不连接模型服务。
// node examples/ui_layout_check.cjs；截图写入 build/ui-review/。
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const {chromium} = require('playwright');

(async () => {
  const output = path.resolve(__dirname, '../build/ui-review');
  fs.mkdirSync(output, {recursive: true});
  const browser = await chromium.launch({channel: 'msedge', headless: true});
  try {
    const page = await browser.newPage({reducedMotion: 'reduce'});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.addInitScript(() => {
      const boot = {version: 'test', base_url: 'http://127.0.0.1:1/v1',
        model: 'research-model-with-a-very-long-name-for-layout-checking', api_key_set: false,
        engine_kind: 'agent', has_engine: true, collab: false, compress: true,
        ws: 'D:\\论文资料\\' + '很长的工作目录名称\\'.repeat(5), providers: [],
        skills: [{name: 'galaxy-ui', description: '使用本地素材构建界面。'}]};
      window.layoutEvents = [];
      window.layoutBoot = boot;
      window.uiCalls = [];
      let memories = [];
      window.pywebview = {api: {
        clipboard_paste: async files => {window.clipboardFilesAllowed=files;return window.clipboardPayload||{ok:true,text:''};},
        clipboard_copy_attachment: async id => {window.clipboardCopiedId=id;return {ok:true};},
        clipboard_write_text: async text => {window.copiedText=text;return {ok:true};},
        attachment_import_data: async (name,data) => {window.droppedData=data;return {ok:true,items:[{id:'drop',name}]};},
        boot: async () => boot, pull: async () => ({busy: false, events: window.layoutEvents.splice(0)}),
        list_models: async (base,key) => {window.uiCalls.push(['models',base,key]);if(window.deferModels)return new Promise(resolve=>{window.resolveModels=resolve;});return {ok:true,models:['layout-model','other-live-model']};},
        list_dir: async p => p==='::drives::'?{ok:true,path:'',parent:'',entries:[{name:'D:\\',path:'D:\\',dir:true}]}:
          ({ok:true,path:p==='D:\\'?'D:\\':'D:\\论文资料',parent:'::drives::',entries:[{name:'paper.pdf',dir:false}]}),
        set_folder: async () => '工作目录已更新', preload_skill: async () => '已载入',
        clear: async () => {}, conversation_new: async () => ({ok:true,conversation:null,conversations:{items:[],projects:[],active_id:''}}), conversation_draft: async () => ({ok:true}),
        save_preferences: async v => {boot.preferences={...boot.preferences,...v};window.uiCalls.push(['preferences',v]);return {ok:true,preferences:boot.preferences};},
        save_config: async (...args) => {window.uiCalls.push(['config',args]);boot.reasoning=args[7]?.llm_reasoning_effort||boot.reasoning;return {...boot,ok:true};},
        memory_list: async () => ({ok:true,items:memories}),
        memory_save: async (text,scope,id) => {memories=memories.filter(m=>m.id!==id);memories.push({id:id||'m1',text,scope});return {ok:true,items:memories};},
        memory_delete: async id => {memories=memories.filter(m=>m.id!==id);return {ok:true,items:memories};},
        git_status: async () => ({ok:true,root:'D:/repo',status:' M sample.py',diff:'+changed',staged:'',log:'abc123 test commit'}),
        open_git: async () => {window.uiCalls.push(['git']);return {ok:true,msg:'opened'};},
        task_list: async () => ({ok:true,items:[{id:'t1',text:'研究任务',status:'completed',updated:1,result:'任务结果',steps:['read_file']}]}),
      }};
      document.addEventListener('DOMContentLoaded', () => setTimeout(() => window.dispatchEvent(new Event('pywebviewready')), 0));
    });
    await page.goto(pathToFileURL(path.resolve(__dirname, '../assets/assistant_ui.html')).href);
    await page.waitForSelector('.welcome');
    await page.evaluate(()=>{window.clipboardPayload={ok:true,text:'你好\n粘贴'};});
    await page.locator('#input').fill('abcd');
    await page.locator('#input').evaluate(el=>el.setSelectionRange(1,3));
    await page.locator('#input').press('Control+v');
    await page.waitForFunction(()=>document.getElementById('input').value==='a你好\n粘贴d');
    await page.evaluate(()=>{window.clipboardPayload={ok:true,items:[{id:'paste',name:'clipboard.pdf'}]};});
    await page.locator('#input').press('Control+v');
    await page.waitForSelector('.attachment-chip');
    assert.ok((await page.locator('#attachmentChips').textContent()).includes('clipboard.pdf'));
    await page.locator('.attachment-chip button').first().click();
    await page.waitForFunction(()=>window.clipboardCopiedId==='paste');
    await page.locator('.attachment-chip button').last().click();
    await page.evaluate(()=>{const dt=new DataTransfer();dt.items.add(new File(['dropped text'],'drop.txt',{type:'text/plain'}));document.getElementById('input').dispatchEvent(new DragEvent('drop',{bubbles:true,cancelable:true,dataTransfer:dt}));});
    await page.waitForFunction(()=>window.droppedData===btoa('dropped text'));
    await page.locator('.attachment-chip button').last().click();
    await page.locator('#input').fill('');
    await page.evaluate(() => {
      window.layoutEvents.push({kind: 'ai', text: '方法与局限\n' + '这是一段用于检查长回答阅读宽度的说明。'.repeat(70) +
        '\n```python\n' + 'very_long_code_line = '.repeat(50) + '\n```'});
      window.layoutEvents.push({kind: 'user', text: '请对比论文的实验设置。'.repeat(12)});
      window.layoutEvents.push({kind: 'sys', text: '当前正在处理：' + 'D:\\很长的文件路径\\'.repeat(25)});
    });
    await page.waitForFunction(() => document.querySelectorAll('.gx-row').length >= 3);

    const cases = [[1120,780], [1707,1000], [1920,1080], [2560,1440], [3440,1440],
                   [1024,576], [960,720], [760,540], [768,432], [640,480], [480,360], [380,270]];
    const results = [];
    for (const [width, height] of cases) {
      await page.setViewportSize({width, height});
      const metrics = await page.evaluate(() => {
        const rect = selector => {
          const el = document.querySelector(selector), r = el.getBoundingClientRect();
          return {left:r.left, right:r.right, top:r.top, bottom:r.bottom, width:r.width, height:r.height,
                  clientWidth:el.clientWidth, scrollWidth:el.scrollWidth};
        };
        return {shell:rect('.gx-win'), main:rect('.gx-main'), chat:rect('.gx-chat'),
          composer:rect('.gx-composer'), box:rect('.composer-box'), extra:rect('.composer-extra'), input:rect('#input'), send:rect('#btnSend'),
          title:rect('.gx-titlebar'), side:rect('.gx-side'),
          sideVisible:getComputedStyle(document.querySelector('.gx-side')).display !== 'none',
          rows:[...document.querySelectorAll('.gx-row')].map(el => {const r=el.getBoundingClientRect(); return {left:r.left,right:r.right,width:r.width};}),
          buttons:[...document.querySelectorAll('.gx-titlebar button')].map(el => {const r=el.getBoundingClientRect();return {left:r.left,right:r.right};})};
      });
      const label = `${width}x${height}`;
      assert.ok(Math.abs(metrics.box.left-metrics.extra.left)<1 && Math.abs(metrics.box.right-metrics.extra.right)<1,
                label + ': attachment toolbar and input box must share both edges');
      assert.ok(metrics.shell.width >= width * .90, label + ': shell wastes horizontal space');
      assert.ok(metrics.shell.height >= height * .90, label + ': shell wastes vertical space');
      assert.ok(metrics.shell.right <= width + 1 && metrics.shell.bottom <= height + 1, label + ': shell clipped');
      assert.ok(metrics.chat.height >= 75, label + ': conversation has no usable height');
      assert.ok(metrics.input.height >= 24 && metrics.send.bottom <= metrics.shell.bottom, label + ': composer clipped');
      assert.ok(Math.abs(metrics.chat.left - metrics.composer.left) < 1 && Math.abs(metrics.chat.right - metrics.composer.right) < 1,
                label + ': conversation and composer misaligned');
      assert.ok(metrics.title.scrollWidth <= metrics.title.clientWidth + 1, label + ': title overflows');
      assert.ok(metrics.chat.scrollWidth <= metrics.chat.clientWidth + 1, label + ': message overflows');
      for (const row of metrics.rows) assert.ok(row.width <= 1001 && row.left >= metrics.chat.left && row.right <= metrics.chat.right + 1, label + ': reading column overflows');
      for (const button of metrics.buttons) assert.ok(button.right <= width && button.left >= 0, label + ': header action clipped');
      if (metrics.sideVisible) assert.ok(Math.abs(metrics.side.bottom - metrics.composer.bottom) < 1, label + ': sidebar does not fill body');
      if (width === 1920 || width === 1120 || width === 768) {
        await page.locator('#chat').evaluate(el => {el.scrollTop = 0;});
        await page.screenshot({path:path.join(output, `${label}.png`)});
      }

      await page.locator('#headerSettings').click();
      await page.locator('[data-tab=connection]').click();
      const panel = page.locator('#maskSettings .gx-panel');
      const box = await panel.boundingBox();
      assert.ok(box.x >= 0 && box.y >= 0 && box.x + box.width <= width && box.y + box.height <= height + 1, label + ': settings clipped');
      await page.locator('#btnSave').scrollIntoViewIfNeeded();
      await assert.doesNotReject(() => page.locator('#btnSave').click({trial:true}), label + ': settings actions unreachable');
      await page.locator('#maskSettings [data-close]').first().click();
      if(width<=960) await page.locator('#btnMenu').click();
      await page.locator('#btnSkills').click();
      const drawer = await page.locator('#drawer').boundingBox();
      assert.ok(drawer.x >= 0 && drawer.x + drawer.width <= width + 1, label + ': drawer clipped');
      await page.locator('#drawer .gx-drawer-head button').click();
      await page.locator('#btnContext').click();
      const folder = await page.locator('#maskFolder .gx-panel').boundingBox();
      assert.ok(folder.x >= 0 && folder.x + folder.width <= width + 1, label + ': folder picker clipped');
      await page.locator('#fpSet').scrollIntoViewIfNeeded();
      await assert.doesNotReject(() => page.locator('#fpSet').click({trial:true}), label + ': folder actions unreachable');
      await page.locator('#fpClose').click();
      results.push(label);
    }
    await page.setViewportSize({width:1920,height:1080});
    await page.locator('#input').fill('这是需要保留的多行输入。\n'.repeat(30));
    await page.setViewportSize({width:380,height:270});
    await page.waitForFunction(() => {
      const input = document.getElementById('input');
      return input.getBoundingClientRect().height <= parseFloat(getComputedStyle(input).maxHeight) + 1;
    });
    assert.ok(await page.locator('#chat').evaluate(el => el.clientHeight >= 75), 'resizing a multiline input hides conversation');
    await page.locator('#input').fill('');
    await page.setViewportSize({width:1120,height:780});
    await page.evaluate(() => {window.layoutBoot.model='gpt-4o-mini'; window.layoutBoot.ws='';});
    await page.locator('#headerSettings').click();
    await page.locator('[data-tab=connection]').click();
    await page.locator('#btnSave').click();
    await page.locator('#maskSettings [data-close]').click();
    await page.waitForFunction(() => document.querySelector('.gx-model-name').textContent === 'gpt-4o-mini');
    assert.ok(await page.locator('.gx-side').evaluate(el => el.scrollHeight <= el.clientHeight + 1), 'normal sidebar unnecessarily scrolls');
    await page.locator('#headerSettings').click();
    await page.locator('[data-tab=connection]').click();
    await page.locator('#btnFetchModels').click();
    await page.waitForFunction(()=>document.querySelectorAll('#remoteModelSelect option').length===3);
    assert.equal(await page.locator('#remoteModelSelect option').allTextContents().then(a=>a.includes('gpt-4o-mini')),false);
    await page.locator('#remoteModelSelect').selectOption('other-live-model');
    assert.equal(await page.locator('#model').inputValue(),'other-live-model');
    await page.evaluate(()=>{window.deferModels=true;});
    await page.locator('#btnFetchModels').click();
    await page.waitForFunction(()=>!!window.resolveModels);
    await page.locator('#base').fill('https://changed.invalid/v1');
    await page.evaluate(()=>{window.resolveModels({ok:true,models:['stale-model']});window.deferModels=false;});
    await page.waitForTimeout(50);
    assert.equal(await page.locator('#remoteModelSelect option').count(),1,'stale model response must be discarded');
    await page.locator('[data-close=maskSettings]').click();
    await page.locator('#btnContext').click();
    await page.locator('#fpDrives').click();
    await page.waitForFunction(()=>document.getElementById('fpSet').disabled);
    await page.locator('#fpList .fp-row').click();
    await page.waitForFunction(()=>document.getElementById('fpPath').value==='D:\\');
    assert.equal(await page.locator('#fpSet').isEnabled(),true);
    await page.locator('#fpUp').click();
    await page.waitForFunction(()=>document.getElementById('fpSet').disabled);
    await page.locator('#fpClose').click();
    await page.locator('#btnMemory').click();
    await page.locator('#memoryText').fill('偏好中文 <script>不可执行</script>');
    await page.locator('#memoryScope').selectOption('global');
    await page.locator('#memorySave').click();
    await assert.equal(await page.locator('.memory-item').count(), 1);
    assert.ok(await page.locator('.memory-item p').textContent().then(t=>t.includes('<script>')));
    await page.locator('.memory-item .edit').click();
    await page.locator('#memoryText').fill('已编辑的记忆');
    await page.locator('#memorySave').click();
    await page.waitForFunction(()=>document.querySelector('.memory-item p').textContent==='已编辑的记忆');
    await page.locator('.memory-item .delete').click();
    await page.waitForFunction(()=>!document.querySelector('.memory-item'));
    await page.locator('[data-close=maskMemory]').click();
    await page.locator('#btnGit').click();
    await page.waitForFunction(()=>document.getElementById('gitOutput').textContent.includes('sample.py'));
    await page.locator('[data-git=diff]').click();
    assert.equal(await page.locator('#gitOutput').textContent(), '+changed');
    await page.locator('#gitTerminal').click();
    await page.locator('[data-close=maskGit]').click();
    await page.locator('#btnTasks').click();
    await page.locator('.task-item summary').click();
    assert.equal(await page.locator('.task-item pre').textContent(),'任务结果');
    await page.locator('.task-item .task-continue').click();
    assert.ok((await page.locator('#input').inputValue()).includes('任务结果'));
    await page.locator('#input').fill('');
    await page.locator('#quickEffort').selectOption('medium');
    await page.waitForFunction(()=>window.uiCalls.some(c=>c[0]==='config'&&c[1][7]?.llm_reasoning_effort==='medium'));
    await page.locator('#quickProactive').uncheck();
    await page.waitForFunction(()=>window.uiCalls.some(c=>c[0]==='preferences'&&c[1].proactive===false));
    await page.locator('#headerSettings').click();
    await page.locator('#theme').selectOption('dark');
    await page.locator('#fontSize').selectOption('18');
    await page.locator('#saveGeneral').click();
    await page.waitForFunction(()=>document.documentElement.dataset.theme==='dark');
    assert.equal(await page.locator('html').evaluate(el=>getComputedStyle(el).fontSize),'18px');
    await page.locator('#toasts').evaluate(el=>el.innerHTML='');
    await page.screenshot({path:path.join(output,'settings-dark.png')});
    await page.locator('[data-close=maskSettings]').click();
    await page.locator('#btnNew').click();
    await page.screenshot({path:path.join(output,'welcome-dark.png')});
    await page.locator('#headerSettings').click();
    await page.locator('#theme').selectOption('light');
    await page.locator('#fontSize').selectOption('15');
    await page.locator('#saveGeneral').click();
    await page.locator('[data-close=maskSettings]').click();
    await page.locator('#toasts').evaluate(el=>el.innerHTML='');
    await page.screenshot({path:path.join(output,'welcome-light.png')});
    assert.deepEqual(errors, [], 'JavaScript errors');
    fs.writeFileSync(path.join(output, 'results.json'), JSON.stringify({passed:results, javascriptErrors:errors}, null, 2));
    console.log('PASS: layout, long messages/code, dialogs, drawer and multiline input at ' + results.join(', '));
  } finally { await browser.close(); }
})().catch(error => {console.error(error); process.exitCode=1;});
