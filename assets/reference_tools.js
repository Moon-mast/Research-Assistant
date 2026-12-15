/* Local by default. The bridge receives opaque preview keys, never editable search text. */
window.createReferenceTools = function (host) {
  'use strict';
  const {call, submit, selected, toast, openPaper} = host;
  function el(tag, text, cls) {
    const node = document.createElement(tag);
    node.textContent = text || '';
    if (cls) node.className = cls;
    return node;
  }
  function button(text, fn) {
    const b = el('button', text);
    b.type = 'button'; b.onclick = fn;
    return b;
  }
  function check(box, text, value) {
    const label = el('label'), input = el('input');
    input.type = 'checkbox'; input.value = value;
    label.append(input, document.createTextNode(' ' + text)); box.append(label);
  }
  const panel = el('details', '', 'research-summary-card');
  panel.id = 'researchReferences';
  const actions = el('div', '', 'research-actions'), message = el('p', '', 'sub');
  message.setAttribute('role', 'status');
  const preview = el('div'), results = el('div');
  for (const box of [preview, results]) box.style.cssText = 'max-height:36vh;overflow:auto;overflow-wrap:anywhere';
  const extract = button('本地提取', load), lookup = button('检索并核验 DOI', search), download = button('下载勾选的公开 PDF', save);
  lookup.disabled = download.disabled = true;
  actions.append(extract, lookup, download);
  panel.append(el('summary', '参考文献提取与核验'), el('p', '先在下方选择来源论文。本地提取最多 200 条；每批最多勾选 10 条。只勾选可公开的书目，不要提交未公开题名。', 'sub'), actions, message, results, preview);
  document.getElementById('researchLibrary').before(panel);
  let sources = [], rows = new Map(), jobId = '', matches = new Map();
  const snapshot = () => Array.from(selected).sort();
  function keys(box) {
    if (JSON.stringify(snapshot()) !== JSON.stringify(sources)) {
      toast('来源选择已变化，请重新提取'); return;
    }
    const list = Array.from(box.querySelectorAll('input:checked'), input => input.value);
    if (!list.length || list.length > 10) { toast('请勾选 1–10 条'); return; }
    return list;
  }
  const query = row => [row.arxiv && 'arXiv:' + row.arxiv, row.doi && 'DOI:' + row.doi].filter(Boolean).join(' · ') || row.title;
  async function load() {
    const ids = snapshot();
    if (!ids.length) return toast('请先选择来源论文');
    extract.disabled = lookup.disabled = download.disabled = true;
    preview.replaceChildren(); results.replaceChildren(); message.textContent = '正在本地提取…';
    try {
      const r = await call('research_references', [ids]);
      sources = ids; rows = new Map(r.items.map(row => [row.key, row]));
      message.textContent = rows.size ? `本地提取 ${rows.size} 条${r.limited ? '（已达上限）' : ''}，请核对拟发送内容。` : '未找到参考文献区，请检查原文或补做 OCR。';
      for (const row of rows.values()) {
        const card = el('article', '', 'research-summary-card');
        if (row.reason) card.append(el('small', row.reason));
        else { check(card, '拟发送：' + query(row), row.key); lookup.disabled = false; }
        card.append(el('p', row.quote, 'sub'), button(`${row.source_title} · 第 ${row.page} 页`, () => openPaper(row.source)));
        preview.append(card);
      }
    } catch (e) { message.textContent = e.message; toast(e.message); }
    finally { extract.disabled = false; }
  }
  function search() {
    const list = keys(preview);
    if (list) submit('research_reference_lookup', [list, true], `确认这 ${list.length} 条书目可公开检索？`,
      '仅向 arXiv / Crossref 发送以下标识或题名，不发送正文、引用原句或文件。请排除非公开信息。\n' + list.map(k => query(rows.get(k))).join('\n'));
  }
  function save() {
    const list = keys(results);
    if (list) submit('research_reference_download', [jobId, list, true], `下载并导入 ${list.length} 篇公开 PDF？`,
      '仅从 arXiv 下载，每篇最多 100 MB；跳过库内及重复编号。\n' + list.map(k => matches.get(k).arxiv.arxiv).join('\n'));
  }
  function finishJob(j) {
    if (j.action === 'reference_download') {
      if (j.status === 'completed') download.disabled = true;
      return false; // The workspace refreshes imports and displays per-file errors.
    }
    if (j.action !== 'reference_lookup') return false;
    const status = document.getElementById('researchStatus');
    results.replaceChildren(); download.disabled = true; jobId = j.id;
    const items = j.result?.items || [];
    if (j.status !== 'completed' || !items.every(item => rows.has(item.key))) {
      status.textContent = message.textContent = j.status === 'cancelled' ? '已取消核验' : j.error || '提取结果已变化，请重新核验';
      return true;
    }
    matches = new Map(items.map(item => [item.key, item]));
    const labels = {hit: '命中', ambiguous: '歧义', failed: '失败'};
    status.textContent = message.textContent = Object.keys(labels).map(s => labels[s] + ' ' + items.filter(i => i.status === s).length).join(' · ');
    for (const item of items) {
      const card = el('article', '', 'research-summary-card');
      card.append(el('b', labels[item.status] + ' · ' + query(rows.get(item.key))), el('p', item.note, 'sub'));
      if (item.doi) card.append(el('p', `DOI: ${item.doi.doi} · ${item.doi.title} · ${item.doi.author} ${item.doi.year}`));
      if (item.arxiv) {
        const text = `arXiv:${item.arxiv.arxiv} · ${item.arxiv.title}`;
        if (item.status !== 'hit' || item.existing) card.append(el('p', text));
        else { check(card, text, item.key); download.disabled = false; }
        if (item.existing) card.append(button('已在库中 · 阅读', () => openPaper(item.existing)));
      }
      results.append(card);
    }
    results.scrollTop = 0;
    return true;
  }
  return {finishJob};
};
