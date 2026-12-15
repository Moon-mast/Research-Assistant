'use strict';
(() => {
  const $ = id => document.getElementById(id);
  const all = selector => document.querySelectorAll(selector);
  const { paper, links, search, verified, compare, sample, parseCSV, summarize, format } = research;
  function el(tag, cls, ...children) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    node.append(...children);
    return node;
  }
  function svg(tag, attrs, ...children) {
    const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [key, val] of Object.entries(attrs)) node.setAttribute(key, val);
    node.append(...children);
    return node;
  }
  const paths = {
    search: 'M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0zm-2.4 5.6L22 22',
    graph: 'M15 5a3 3 0 1 1-6 0 3 3 0 1 1 6 0zM8 18a3 3 0 1 1-6 0 3 3 0 1 1 6 0zm14 0a3 3 0 1 1-6 0 3 3 0 1 1 6 0zM6.5 15.3l4-7.6m3 0 4 7.6M8 18h8',
    split: 'M3 4h7v16H3zm11 0h7v16h-7z', chart: 'M3 3v18h18m-14-4v-5m5 5V5m5 12V9',
    help: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0zM9 9a3 3 0 1 1 5 2.2q-2 1-2 3M12 17v.1',
    books: 'M3 4h4v16H3zm5 0h4v16H8zm6 1 4-1 4 15-4 1z', sort: 'M3 5h13M3 11h9M3 17h5m10-8v12m-4-4 4 4 4-4',
    swap: 'M3 8h18l-4-4m4 12H3l4 4', table: 'M3 4h18v16H3zm0 5h18m-18 5h18m-12-5v11',
    reset: 'M3 4v6h6m-6 0a9 9 0 1 1 2 8', close: 'M5 5l14 14M5 19 19 5',
    book: 'M12 6Q8 3 2 5v14q6-2 10 1 4-3 10-1V5q-6-2-10 1v14',
    check: 'M12 2 4 5v6q0 7 8 11 8-4 8-11V5zM8 11l3 3 5-5', right: 'M9 5l7 7-7 7',
    file: 'M5 3h9l5 5v13H5zM14 3v6h5M9 13h6m-6 4h5', arrow: 'M4 12h16m-6-6 6 6-6 6',
    copy: 'M8 8h12v13H8zM4 16H3V3h12v1'
  };
  const icon = key => svg('svg', { class: 'icon', viewBox: '0 0 24 24', 'aria-hidden': 'true' }, svg('path', { d: paths[key] }));
  all('[data-icon]').forEach(node => node.replaceWith(icon(node.dataset.icon)));
  function button(cls, action, ...children) {
    const btn = el('button', cls, ...children);
    btn.type = 'button';
    btn.onclick = action;
    return btn;
  }
  function copyButton(text) {
    const btn = button('link', async () => {
      try {
        await navigator.clipboard.writeText(text);
        btn.replaceChildren(icon('check'), '已复制');
      } catch {
        btn.replaceChildren('请选中文字复制');
      }
    }, icon('copy'), '复制');
    return btn;
  }
  const badge = doc => el('span', `badge ${doc.color}`, doc.id);
  const title = doc => el('span', 'doc-title', badge(doc), doc.title);
  const nav = all('[data-view]');
  function show(name) {
    if ($('source').open) closeSource();
    nav.forEach(btn => {
      const active = btn.dataset.view === name;
      $(btn.dataset.view).hidden = !active;
      if (active) btn.setAttribute('aria-current', 'page');
      else btn.removeAttribute('aria-current');
    });
    if (name === 'graph') renderGraph();
    if (name === 'compare') renderComparison();
    window.scrollTo(0, 0);
  }
  nav.forEach(btn => btn.onclick = () => show(btn.dataset.view));
  $('help').onclick = () => $('guide').showModal();
  $('close').onclick = () => $('guide').close();
  for (const doc of library) {
    for (const id of ['scope', 'first', 'second']) {
      const option = el('option', '', id === 'scope' ? doc.id + ' · ' + doc.tag : doc.id + ' · ' + doc.title);
      option.value = doc.id;
      $(id).append(option);
    }
  }

  // A reference is always resolved against its own document, including cross-view jumps.
  let results = [], current, page = 1, graphId = library[0].id;
  const readerHome = $('reader').parentNode;
  let previousReader;
  function closeSource() {
    $('source').close();
    readerHome.append($('reader'));
    ({ current, page } = previousReader);
    if (results.length) renderReader();
    else $('reader').replaceChildren(el('div', 'empty', '暂无可核对的引句。'));
  }
  $('back').onclick = closeSource;
  $('source').oncancel = event => { event.preventDefault(); closeSource(); };
  function openReader(ref, focus = false) {
    if (!verified(ref)) {
      $('reader').replaceChildren(el('p', 'empty', '引句与原文不符，无法定位。'));
      return;
    }
    const modal = focus && ($('search').hidden || window.matchMedia('(max-width: 880px)').matches);
    if (modal) {
      previousReader = { current, page };
      $('source').append($('reader'));
      $('source').showModal();
    }
    current = ref;
    page = ref.page;
    renderReader();
    if ($('source').open) return;
    all('.hit').forEach((node, i) => node.setAttribute('aria-pressed', results[i] === ref));
    if (focus) {
      $('reader').focus({ preventScroll: true });
      $('reader').scrollIntoView({ block: 'nearest' });
    }
  }
  function renderReader() {
    const doc = paper(current.id);
    const [section, text] = doc.pages[page - 1];
    const onRef = page === current.page;
    const heading = el('div', 'row panel-head', el('h2', '', icon('book'), '原文核对'),
      onRef ? el('span', 'checked', icon('check'), '引句逐字相符') : button('link', () => openReader(current), '返回引句'));
    const tabs = el('div', 'tabs');
    doc.pages.forEach(([label], i) => {
      const tab = button('', () => { page = i + 1; renderReader(); $('pages').children[i].focus({ preventScroll: true }); }, `P${i + 1} ${label}`);
      tab.setAttribute('aria-pressed', page === i + 1);
      tabs.append(tab);
    });
    tabs.id = 'pages';
    const body = el('p', 'page-text');
    if (onRef) body.append(text.slice(0, current.start), el('mark', '', current.quote), text.slice(current.end));
    else body.append(text);
    const info = el('div', 'row', el('span', 'small', onRef ? `第 ${page} 页 · 第 ${current.start + 1}–${current.end} 字符` : `第 ${page} 页 · ${section}`));
    if (onRef) info.append(copyButton(`「${current.quote}」—— 自制示例 ${doc.id}《${doc.title}》第 ${page} 页`));
    const actions = el('div', 'actions',
      button('soft', () => { graphId = doc.id; show('graph'); }, icon('graph'), '查看关系'),
      button('soft', () => {
        $('first').value = doc.id;
        if ($('second').value === doc.id) $('second').value = library.find(d => d !== doc).id;
        show('compare');
      }, icon('split'), '对比文献'));
    if (doc.rows) actions.append(button('soft', () => show('chart'), icon('chart'), '数据图表'));
    $('reader').replaceChildren(heading, el('div', 'reader-body', title(doc),
      el('p', 'small', `${doc.year} · ${doc.method} · 自制示例 / ${doc.pages.length} 页`), tabs, body, info, actions));
  }
  function retrieve() {
    const query = $('query').value.trim();
    results = search(query, $('scope').value).filter(verified);
    $('count').textContent = `${results.length} 篇`;
    const hits = $('hits');
    hits.replaceChildren();
    if (!results.length) {
      hits.append(el('div', 'panel empty', icon('search'), el('h3', '', '没有找到相关证据'), '试试“树冠覆盖率”“通风”等关键词，或扩大检索范围。'));
      $('reader').replaceChildren(el('div', 'empty', '暂无可核对的引句。'));
      return;
    }
    for (const ref of results) {
      const doc = paper(ref.id);
      const hit = button('hit panel', () => openReader(ref, true),
        el('span', 'row', title(doc), icon('right')),
        el('span', 'quote', ref.quote),
        el('span', 'row small', el('span', '', icon('file'), `第 ${ref.page} 页 · ${ref.section}`), `${doc.year} · ${doc.method}`));
      hits.append(hit);
    }
    hits.append(el('p', 'small', '按词项与章节排序，每篇取一句。原文摘录不是模型回答，相关性不代表结论正确。'));
    openReader(results[0]);
  }
  $('query-form').onsubmit = event => { event.preventDefault(); retrieve(); };
  $('scope').onchange = retrieve;
  all('.suggest button').forEach(btn => btn.onclick = () => { $('query').value = btn.textContent; $('scope').value = ''; retrieve(); });

  function graphControl(node, label, action) {
    node.setAttribute('role', 'button');
    node.setAttribute('aria-label', label);
    node.setAttribute('tabindex', '0');
    node.onclick = action;
    node.onkeydown = e => {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); action(); }
    };
    return node;
  }
  function renderGraph() {
    const doc = paper(graphId);
    const direct = links.filter(l => l.from === doc.id || l.to === doc.id);
    const neighbors = new Set(direct.flatMap(l => [l.to, l.from]));
    const network = svg('svg', { viewBox: '0 0 600 390', 'aria-label': '文献引用关系' });
    const defs = svg('defs', {});
    for (const key of ['active', 'muted']) {
      defs.append(svg('marker', { id: key, markerWidth: 8, markerHeight: 8, refX: 7, refY: 4, orient: 'auto' },
        svg('path', { d: 'M0 0L8 4L0 8Z', fill: key === 'active' ? '#218a74' : '#a9bcb9' })));
    }
    network.append(defs);
    const point = d => [d.x * 6, d.y * 3.9];
    for (const link of links) {
      const [x, y] = point(paper(link.from)), [u, v] = point(paper(link.to));
      // Clip the arrow tip just outside the destination's rounded rectangle.
      const t = Math.min(60 / Math.abs(u - x), 35 / Math.abs(v - y));
      const d = `M${x} ${y}L${u - (u - x) * t} ${v - (v - y) * t}`;
      const tone = direct.includes(link) ? 'active' : 'muted';
      network.append(graphControl(svg('g', { class: `edge ${tone}` }, svg('path', { d, class: 'target' }),
        svg('path', { d, class: 'stroke', 'marker-end': `url(#${tone})` })),
      `${link.from} 引用 ${link.to}，查看引句`, () => openReader(link.ref, true)));
    }
    for (const item of library) {
      const [x, y] = point(item);
      const state = doc === item ? 'selected' : neighbors.has(item.id) ? 'neighbor' : 'other';
      const group = svg('g', { class: `vertex ${state}`, transform: `translate(${x} ${y})`, 'aria-pressed': item === doc },
        svg('rect', { x: -55, y: -30, width: 110, height: 60, rx: 14 }),
        svg('text', { y: -5 }, item.id), svg('text', { y: 16 }, item.tag));
      network.append(graphControl(group, `${item.id} ${item.title}`, () => {
        graphId = item.id; renderGraph(); document.querySelector('.vertex.selected').focus({ preventScroll: true });
      }));
    }
    $('map').replaceChildren(network);
    $('graph-count').textContent = `${library.length} 个节点 · ${links.length} 条引用`;
    const related = el('div', 'relations');
    for (const link of direct) {
      const other = paper(link.from === doc.id ? link.to : link.from);
      related.append(button('relation', () => openReader(link.ref, true),
        el('span', 'row', `${link.from} → ${link.to}　${other.tag}`, icon('right')),
        el('span', 'small', link.ref.quote)));
    }
    const outgoing = direct.filter(l => l.from === doc.id).length;
    $('connections').replaceChildren(title(doc), el('p', 'small', `${doc.year} · 本库引用 ${outgoing} 篇 · 本库被引 ${direct.length - outgoing} 次`),
      el('h3', '', '引用原句'), related, button('link', () => {
        $('scope').value = doc.id; $('query').value = '主要结果'; show('search'); retrieve(); openReader(results[0], true);
      }, '阅读这篇文献', icon('arrow')));
  }

  function renderComparison() {
    const a = $('first'), b = $('second');
    for (const option of a.options) option.disabled = option.value === b.value;
    for (const option of b.options) option.disabled = option.value === a.value;
    const { same, columns } = compare(a.value, b.value);
    const summary = same ? '指标同名，仍需检查对照点、时间与样本，不能据此直接排名。' : '测量指标不同，不宜将温差直接相减或排序。';
    const details = $('comparison');
    details.replaceChildren(el('div', same ? 'notice' : 'notice warn', icon('help'), summary));
    const meta = el('div', 'compare-row');
    for (const { doc } of columns) meta.append(el('div', '', badge(doc), ` ${doc.metric} · ${doc.method} · ${doc.year}`));
    details.append(meta);
    columns[0].refs.forEach(({ section }, i) => {
      const row = el('div', 'compare-row');
      for (const { refs } of columns) {
        const ref = refs[i];
        row.append(el('div', '', el('p', '', ref.quote), button('link', () => openReader(ref, true),
          `${ref.id} · 第 ${ref.page} 页`, icon('arrow'))));
      }
      details.append(el('h3', '', section), row);
    });
  }
  $('first').value = 'D01'; $('second').value = 'D02';
  $('first').onchange = $('second').onchange = renderComparison;
  $('swap').onclick = () => { [$('first').value, $('second').value] = [$('second').value, $('first').value]; renderComparison(); };

  let table, chartType = 'line';
  function makeChart(column, stats) {
    const { rows, header } = table;
    const bar = chartType === 'bar';
    const low = Math.min(0, stats.min), high = Math.max(0, stats.max) || (low ? 0 : 1);
    const left = 112, width = 532, bottom = 246;
    const y = n => bottom - 208 * (n - low) / (high - low);
    const span = rows.at(-1)[0] - rows[0][0];
    const x = i => left + width * (bar ? (i + 0.5) / stats.n : (rows[i][0] - rows[0][0]) / span);
    const chart = svg('svg', { class: 'chart', viewBox: '0 0 720 302', role: 'img', 'aria-label': stats.caption });
    const label = (x, y, text, anchor = 'middle') => {
      const value = String(text);
      const attrs = { x, y, 'text-anchor': anchor };
      if (value.length > 9) Object.assign(attrs, { textLength: 94, lengthAdjust: 'spacingAndGlyphs' });
      return svg('text', attrs, value);
    };
    for (let i = 0; i <= 4; i++) {
      const v = low + (high - low) * i / 4;
      chart.append(svg('path', { d: `M${left} ${y(v)}h${width}`, class: 'gridline' }), label(left - 12, y(v) + 5, Number(v.toFixed(6)), 'end'));
    }
    chart.append(svg('path', { d: `M${left} ${y(0)}h${width}`, class: 'baseline' }));
    if (!bar) chart.append(svg('polyline', { points: rows.map((r, i) => `${x(i)},${y(r[column])}`).join(' '), class: 'curve' }));
    const w = Math.min(42, width * 0.7 / stats.n);
    let lastLabel = -Infinity;
    rows.forEach((r, i) => {
      const v = r[column], cx = x(i), cy = y(v);
      const shape = bar ? svg('rect', { x: cx - w / 2, y: Math.min(y(0), cy), width: w, height: Math.abs(y(0) - cy), rx: Math.min(4, w / 4) }) :
        svg('circle', { cx, cy, r: stats.n > 60 ? 2 : 5 });
      shape.append(svg('title', {}, `${header[0]}: ${r[0]} · ${header[column]}: ${v}`));
      chart.append(shape);
      if (stats.n <= 8 && rows.every((row, j) => !j || x(j) - x(j - 1) > 58) && String(v).length <= 6) chart.append(label(cx, cy - 12, v));
      if (i === stats.n - 1 || (cx - lastLabel > 128 && x(stats.n - 1) - cx > 128) || i === 0) {
        chart.append(label(cx, bottom + 32, r[0])); lastLabel = cx;
      }
    });
    return chart;
  }
  function draw() {
    if (!table) return;
    const col = $('metric').selectedIndex + 1, stats = summarize(table, col);
    const metrics = el('div', 'stats');
    for (const [name, value] of [['数据点', stats.n], ['均值', stats.mean], ['最大值', stats.max], ['净变化', stats.delta]]) {
      metrics.append(el('div', '', el('span', 'small', name), el('strong', '', format(value))));
    }
    const source = $('csv').value === sample ? 'D01 自制示例' : '当前输入';
    const caption = `${stats.caption}（${source}；按行等权，最多保留四位小数。）`;
    const axes = el('div', 'row axis', el('span', '', `纵轴 · ${table.header[col]}`), el('span', '', `横轴 · ${table.header[0]}`));
    $('plot').replaceChildren(metrics, axes, el('div', 'chart-scroll', makeChart(col, stats)),
      el('div', 'caption', el('div', 'row', el('h3', '', '定量图注'), copyButton(caption)), el('p', '', caption)));
  }
  function compute() {
    const previous = $('metric').value;
    $('origin').textContent = $('csv').value === sample ? 'D01 · 自制示例 / 树冠覆盖分组' : '当前输入 · 未核验数据来源';
    try {
      table = parseCSV($('csv').value);
    } catch (error) {
      table = null;
      $('csv-error').textContent = error.message;
      $('metric').replaceChildren(); $('metric').disabled = true;
      $('plot').replaceChildren(el('p', 'empty', '请修正左侧数据后重新计算。'));
      return;
    }
    $('csv-error').textContent = '';
    $('metric').disabled = false;
    $('metric').replaceChildren(...table.header.slice(1).map(name => el('option', '', name)));
    if (table.header.slice(1).includes(previous)) $('metric').value = previous;
    draw();
  }
  $('csv').oninput = () => {
    table = null; $('metric').disabled = true; $('csv-error').textContent = '';
    $('origin').textContent = '内容已编辑 · 尚未计算';
    $('plot').replaceChildren(el('p', 'empty', '数据已变更，请点击“重新计算”。'));
  };
  $('restore').onclick = () => { $('csv').value = sample; $('metric').replaceChildren(); compute(); };
  $('metric').onchange = draw;
  $('compute').onclick = compute;
  all('[data-chart]').forEach(btn => btn.onclick = () => {
    chartType = btn.dataset.chart;
    all('[data-chart]').forEach(b => b.setAttribute('aria-pressed', b === btn));
    draw();
  });
  $('csv').value = sample;
  compute();
  retrieve();
})();
