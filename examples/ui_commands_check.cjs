// 执行界面中的真实命令函数，检查 /folder 与 Python 桥接的方法名及参数。
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const html = fs.readFileSync(path.join(__dirname, '../assets/assistant_ui.html'), 'utf8');
for (const match of html.matchAll(/<script[^>]*>([\s\S]*?)<\/script>/gi)) new Function(match[1]);
const start = html.indexOf('  function command(c){');
const end = html.indexOf('  /* ---------- 浏览器预览', start);
assert.ok(start >= 0 && end > start);
let selected, opened = 0;
const context = {api: {set_folder: async p => { selected = p; return 'ok'; }},
  toast() {}, refreshBoot() {}, openFolderPicker() { opened++; }};
vm.createContext(context);
vm.runInContext(html.slice(start, end), context);
(async () => {
  const folder = 'D:\\论文库\\Test Folder';
  context.command('/folder ' + folder);
  await Promise.resolve();
  assert.equal(selected, folder);
  context.command('/folder');
  assert.equal(opened, 1);
  console.log('UI JavaScript syntax and /folder command OK');
})().catch(error => { console.error(error); process.exitCode = 1; });
