"""Offline checks for the static demo. Python 3.10+ and Node 22.13+; no server or browser."""
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1] / 'demo'
SCRIPTS = ['corpus.js', 'engine.js', 'app.js']
FILES = {'index.html', 'style.css', 'city.svg', 'mark.svg', *SCRIPTS}


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = {}
        self.scripts = []
        self.csp = ''
        self.nodes = []
        self.stack = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        assert tag not in ('iframe', 'object', 'embed', 'base', 'video', 'audio')
        assert a.get('type') != 'file' and not any(k.startswith('on') for k in a)
        assert not {'action', 'formaction', 'srcset', 'style'} & a.keys()
        for key in ('href', 'src'):
            if key in a:
                assert a[key] in FILES
        if tag == 'script':
            assert 'defer' in a
            self.scripts.append(a['src'])
        if a.get('http-equiv') == 'Content-Security-Policy':
            self.csp = a['content']
        if 'id' in a:
            assert a['id'] not in self.ids
            self.ids[a['id']] = tag
        parent = self.stack[-1] if self.stack else None
        self.nodes.append([parent, tag, a, ''])
        if tag not in ('meta', 'link', 'img', 'input'):
            self.stack.append(len(self.nodes) - 1)

    def handle_endtag(self, tag):
        assert self.nodes[self.stack.pop()][1] == tag

    def handle_data(self, text):
        if self.stack and text.strip():
            node = self.nodes[self.stack[-1]]
            assert node[1] != 'script'
            node[3] += text.strip()


def static_check():
    assert not ROOT.is_symlink() and {p.name for p in ROOT.iterdir()} == FILES
    assert all(p.is_file() and p.resolve().parent == ROOT.resolve() and not p.is_symlink() for p in ROOT.iterdir())
    files = {name: (ROOT / name).read_text('utf-8') for name in FILES}
    page = Page()
    page.feed(files['index.html'])
    assert not page.stack and page.scripts == SCRIPTS
    rules = dict(item.strip().split(' ', 1) for item in page.csp.split(';'))
    for k in ('default-src', 'connect-src', 'form-action', 'base-uri', 'worker-src', 'object-src', 'frame-src'):
        assert rules[k] == "'none'"
    for k in ('script-src', 'img-src', 'style-src'):
        assert rules[k] == "'self'"
    for name in ('mark.svg', 'city.svg'):
        for elem in ET.fromstring(files[name]).iter():
            assert elem.tag.split('}')[-1] not in ('script', 'foreignObject', 'image')
            assert all(v.startswith('#') for k, v in elem.attrib.items() if k.endswith('href'))
    assert re.findall(r'url\((.*?)\)', files['style.css']) == ["'city.svg'"]
    assert '@import' not in files['style.css']
    source = '\n'.join(files[s] for s in SCRIPTS)
    assert not re.search(r'\b(fetch|XMLHttpRequest|WebSocket|EventSource|sendBeacon|Worker|import|require|eval|Function|localStorage|sessionStorage|indexedDB|FileReader|pywebview|Bridge|innerHTML|outerHTML|insertAdjacentHTML)\b', source)
    assert not re.search(r'https?://|localhost|127\.0\.0\.1|/api/', source.replace('http://www.w3.org/2000/svg', ''))
    assert set(re.findall(r"\$\('([^']+)'\)", source)) <= set(page.ids) | {'pages'}
    print(f'PASS static: {len(files)} local files, {sum(len(v.encode()) for v in files.values())} bytes, CSP and resource checks', flush=True)
    return [files[name] for name in SCRIPTS], page.nodes


# Feed only the allowlisted sources over stdin. No file permissions, module loader, network
# globals, environment or host functions are given to the demo context.
RUNNER = r"""
const vm = require('node:vm');
const data = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
const context = vm.createContext({}, {codeGeneration: {strings: false, wasm: false}});
function run(code, filename) { return vm.runInContext(code, context, {filename, timeout: 3000}); }
run(data.sources[0], 'corpus.js');
run(data.sources[1], 'engine.js');
console.log(run(data.checks, 'logic-tests'));
run('const markup = ' + JSON.stringify(data.nodes), 'markup');
run(data.dom, 'dom-stub');
run(data.sources[2], 'app.js');
console.log(run(data.actions, 'interaction-tests'));
"""

CHECKS = r"""
let checks = 0;
function ok(value, msg) { if (!value) throw Error(msg); checks++; }
function rejects(fn) { let threw = false; try { fn(); } catch { threw = true; } ok(threw, 'expected rejection: '+fn); }
const {search, verified, compare, paper, links, parseCSV, summarize, sample} = research;
ok(typeof process === 'undefined' && typeof require === 'undefined' && typeof fetch === 'undefined', 'host leaked');
ok(library.length === 6 && new Set(library.map(d => d.id)).size === 6, 'library ids');
for (const [query, id, page] of [
  ['树冠覆盖率如何影响街道降温？','D01',2], ['水体在夜间也能降温吗？','D03',2],
  ['屋顶地表温度','D04',2], ['树冠研究有哪些局限？','D01',3], ['夜间通风','D05',2],
  ['canopy cooling','D01',2], ['热舒适','D06',2], ['公园冷岛','D02',2], ['树冠覆盖率研究方法','D01',1]
]) {
  const hits = search(query);
  ok(hits[0]?.id === id && hits[0].page === page, query + ': ' + JSON.stringify(hits[0]));
  ok(hits.every(verified) && hits.every((ref, i) => !i || hits[i-1].score >= ref.score), 'ranking');
  ok(new Set(hits.map(r => r.id)).size === hits.length, 'duplicate');
}
for (const q of ['   ', '量子计算', '外星生命有哪些研究方法？', '<script>alert(123)</script>']) ok(!search(q).length, q);
ok(!search('树冠', 'D03').length && search('树冠', 'D02')[0].id === 'D02', 'scope');
const hit = search('水体在夜间也能降温吗？')[0];
ok(hit.start > 0 && hit.quote.includes('0.4 °C'), 'non-zero quote offset');
for (const change of [{id:'D04'}, {page:3}, {start:-1}, {end:10000}, {quote:'伪造'}, {section:'伪造'}, {start:1.5}])
  ok(!verified({...hit, ...change}), 'accepted tamper '+JSON.stringify(change));
ok(links.length === 6 && links.every(l => l.from !== l.to && paper(l.to) && l.ref.id === l.from && verified(l.ref) && l.ref.quote.includes(`[${l.to}]`)), 'links');
ok(links.filter(l=>l.to==='D01').length===3, 'citation direction');
for (const doc of library) {
  ok(doc.pages.length === 3 && links.some(l=>l.to===doc.id || l.from===doc.id), 'disconnected');
  for (const other of library) if (doc !== other) {
    const pair = compare(doc.id, other.id);
    ok(pair.same === (doc.metric === other.metric) && pair.columns.every(c=>c.refs.every(verified)), 'comparison');
  }
}
rejects(()=>compare('D01','D01')); rejects(()=>compare('D01','D99'));
const data = parseCSV(sample), stats = summarize(data, 1);
ok(stats.n === 6 && stats.delta === 1.9 && stats.min === 0.4 && stats.max === 2.3 && stats.caption.includes('1.4667'), 'sample');
ok(summarize(data,2).trend === '保持不变', 'constant');
ok(summarize(parseCSV('\ufeff时间,温度\r\n1,0\r\n2,-4\r\n3,-2'),1).trend === '有升有降', 'mixed');
ok(summarize(parseCSV('x,y\n1,-0.2\n4,-2.7'),1).trend === '单调不增', 'decreasing');
rejects(()=>summarize(data,0)); rejects(()=>summarize(data,3));
for (const raw of ['', 'x,y\n1,1', 'x,x\n1,1\n2,1', 'x,y\n1,\n2,3', 'x,y\n1,1\n1,2', 'x,y\n2,1\n1,2',
  'a,b,c,d,e,f,g\n1,1,1,1,1,1,1\n2,1,1,1,1,1,1', 'x,y\n1,Infinity\n2,3', 'x,y\n1,NaN\n2,3', 'x,y\n1,1000000001\n2,3',
  'x,y\n1,=4*3\n2,3', 'x,y\n1,1,2\n2,2', 'x,<svg>\n1,1\n2,2', 'x,y\n1,0.00001\n2,1', 'z'.repeat(12001),
  'x,y\n'+Array.from({length:201},(_,i)=>i+',1').join('\n')]) rejects(()=>parseCSV(raw));
`PASS logic: ${checks} assertions, ${links.length} directed references, 30 ordered comparisons`;
"""

# Only the node operations needed by app.js. This tests event wiring, not browser rendering.
DOM = r"""
class Stub {
  constructor(tag, attrs={}, text='') {
    this.tag=tag; this.attrs=attrs; this.dataset={}; this.children=[]; this.hidden='hidden' in attrs;
    this.id=attrs.id; this.className=attrs.class; this._value=attrs.value; this.text=text;
    for(const [k,v] of Object.entries(attrs)) if(k.startsWith('data-')) this.dataset[k.slice(5)]=v;
  }
  setAttribute(k,v){ this.attrs[k]=String(v); if(k==='class') this.className=v; }
  removeAttribute(k){ delete this.attrs[k]; }
  append(...items){ for(const item of items){
    if(typeof item==='string'){this.text+=item;continue;}
    if(item.parentNode) item.parentNode.children=item.parentNode.children.filter(c=>c!==item);
    item.parentNode=this; this.children.push(item);
  }}
  replaceWith(item){const kids=this.parentNode.children;kids[kids.indexOf(this)]=item;item.parentNode=this.parentNode;}
  replaceChildren(...items){this.children=[];this.text='';if(this.tag==='select') this._value=undefined;this.append(...items);}
  get textContent(){return this.text+this.children.map(c=>c.textContent).join('');}
  set textContent(value){this.replaceChildren(String(value));}
  get options(){return this.children;}
  get selectedIndex(){return this.children.findIndex(c=>c.value===this.value);}
  get value(){return this._value ?? (this.tag==='select' ? this.children[0]?.value : this.text) ?? '';}
  set value(v){this._value=v;}
  focus(){} scrollIntoView(){} showModal(){this.open=true;} close(){this.open=false;}
  flat(){return [this,...this.children.flatMap(c=>c.flat())];}
}
const nodes=[];
for(const [parent,tag,attrs,text] of markup){ const n=new Stub(tag,attrs,text); nodes.push(n); nodes[parent]?.append(n); }
const root=nodes[0], byId=id=>root.flat().find(n=>n.id===id);
function find(sel){return root.flat().filter(n=>{
  if(sel==='.suggest button')return n.tag==='button' && n.parentNode.className==='suggest';
  if(sel.startsWith('['))return sel.slice(1,-1) in n.attrs;
  return sel.slice(1).split('.').every(k=>(n.className||'').split(' ').includes(k));
});}
const document={getElementById:byId,createElement:t=>new Stub(t),createElementNS:(_,t)=>new Stub(t),querySelectorAll:find,querySelector:s=>find(s)[0]};
let narrow=false;
const window={scrollTo(){},matchMedia:()=>({matches:narrow})};
"""

ACTIONS = r"""
const before=checks, view=i=>find('[data-view]')[i].onclick();
ok(find('.hit').length>=2 && byId('reader').textContent.includes('2.3 °C'), 'initial');
find('.hit')[1].onclick(); ok(byId('reader').textContent.includes('D02'), 'select result');
byId('pages').children[2].onclick(); ok(byId('reader').textContent.includes('返回引句'), 'page');
find('.suggest button')[0].onclick(); ok(byId('reader').textContent.includes('近岸点'), 'prompt');
narrow=true; find('.hit')[0].onclick(); ok(byId('source').open, 'mobile'); byId('back').onclick(); narrow=false;
view(1); ok(find('.vertex').length===6 && find('.edge').length===6,'network');
find('.vertex')[2].onclick(); ok(byId('connections').textContent.includes('D03'), 'node');
find('.edge')[0].onclick(); ok(byId('source').open && byId('source').textContent.includes('D02'), 'edge'); byId('back').onclick();
ok(byId('reader').textContent.includes('近岸点'), 'restore reader');
view(2); byId('second').value='D04'; byId('second').onchange(); ok(find('.warn').length===1,'warning');
byId('swap').onclick();ok(byId('first').value==='D04','swap');
find('.compare-row')[1].children[0].children[1].onclick();ok(byId('source').textContent.includes('绿屋顶'),'compare source');byId('back').onclick();
view(3); ok(byId('plot').textContent.includes('1.4667'), 'sample plot');
byId('csv').value='x,y\n1,=1\n2,2';byId('csv').oninput();ok(!find('.chart').length,'stale chart');
byId('compute').onclick();ok(byId('csv-error').textContent.includes('第 2 行'),'error');
byId('csv').value='x,y,z\n1,0,4\n2,2,3\n4,-1,2';byId('compute').onclick();find('[data-chart]')[1].onclick();
ok(find('.chart')[0].children.filter(n=>n.tag==='rect').length===3,'bar chart');
byId('metric').value='z';byId('metric').onchange();ok(byId('plot').textContent.includes('单调不增'),'column');
byId('restore').onclick();ok(byId('plot').textContent.includes('1.4667'),'reset');
view(0);byId('query').value='量子计算';byId('query-form').onsubmit({preventDefault(){}});ok(!find('.hit').length && !find('.checked').length,'empty');
`PASS UI logic: ${checks-before} assertions using DOM stubs (not a browser or layout test)`;
"""


def main():
    if not __debug__:
        raise RuntimeError('Run without -O to keep assertions enabled')
    sources, nodes = static_check()
    node = shutil.which('node')
    if not node:
        raise RuntimeError('Node.js 22.13+ is required')
    payload = json.dumps(dict(sources=sources, nodes=nodes, checks=CHECKS, dom=DOM, actions=ACTIONS))
    env = {k: os.environ[k] for k in ('SystemRoot', 'WINDIR') if k in os.environ}
    subprocess.run([node, '--permission', '--no-addons', '-e', RUNNER], cwd=ROOT, env=env,
                   input=payload.encode('ascii'), check=True, timeout=20)


if __name__ == '__main__':
    main()
