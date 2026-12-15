// Pure computation. Offsets refer to the unmodified page text, not the normalized search key.
const research = (() => {
  const paper = id => library.find(doc => doc.id === id);
  function extract(doc, page, start, end) {
    const [section, text] = doc.pages[page - 1];
    return { id: doc.id, page, section, start, end, quote: text.slice(start, end) };
  }
  function verified(ref) {
    if (!ref) return false;
    const { id, page, start, end, section, quote } = ref;
    const source = paper(id)?.pages[page - 1];
    return Boolean(source && source[0] === section && [page, start, end].every(Number.isInteger) &&
      start >= 0 && start < end && end <= source[1].length && source[1].slice(start, end) === quote);
  }
  const passages = library.flatMap(doc => doc.pages.flatMap(([, text], i) =>
    Array.from(text.matchAll(/[^。！？]+[。！？]?/gu), m => extract(doc, i + 1, m.index, m.index + m[0].length))));

  // Citation direction comes only from explicit [Dnn] mentions, never topic similarity.
  const links = passages.flatMap(ref => Array.from(ref.quote.matchAll(/\[(D\d+)\]/g), m =>
    ({ from: ref.id, to: m[1], ref })));
  const normalize = text => text.normalize('NFKC').toLowerCase();
  const aliases = [
    [/canopy|树木覆盖|树荫覆盖/g, '树冠覆盖'], [/cooling|降温效果|降温多少/g, '降温'],
    [/park|绿地/g, '公园'], [/water|河流|湖泊/g, '水体'], [/roof/g, '屋顶'],
    [/night|晚上|夜晚/g, '夜间'], [/wind/g, '通风'], [/限制|不足|局限性/g, '局限']
  ];
  function terms(text) {
    const list = normalize(text).match(/[\u3400-\u9fff]+|[a-z]+\d*|\d+(?:\.\d+)?%?/g) || [];
    return [...new Set(list.flatMap(part => /[\u3400-\u9fff]/.test(part) ?
      Array.from({ length: part.length - 1 }, (_, i) => part.slice(i, i + 2)) : [part]))];
  }
  const index = passages.map(ref => {
    const doc = paper(ref.id);
    return { ref, words: new Set(terms(ref.quote)), meta: new Set(terms(`${doc.id} ${doc.title} ${doc.method} ${ref.section}`)) };
  });
  function search(input, scope = '') {
    let query = normalize(input.trim().slice(0, 120));
    for (const [pattern, value] of aliases) query = query.replace(pattern, value);
    // An intent alone can browse a section, but it must not make an unrelated topic match.
    const topic = query.replace(/有哪些|是什么|有什么|主要结果|研究|方法|局限|结论|如何|什么|哪些|怎样|是否|请问|一下|多少|主要|的|吗|呢/g, ' ');
    const tokens = terms(terms(topic).length ? topic : query).filter(t => !/^(影响|可以|说明|之间|关系|计算|the|is|of)$/.test(t));
    const intent = /局限|偏差|因果|风险/.test(query) ? '研究局限' : /方法|怎么测|如何测|样本|设计|对照|数据来源/.test(query) ? '研究方法' : '主要结果';
    const weights = tokens.map(t => {
      const count = index.filter(row => row.words.has(t) || row.meta.has(t)).length;
      return [t, Math.log((index.length + 1) / (count + 1)) + 1];
    });
    const best = new Map();
    for (const { ref, words, meta } of index) {
      if (scope && scope !== ref.id) continue;
      const matched = [];
      let score = 0;
      for (const [token, weight] of weights) {
        if (words.has(token)) { score += weight; matched.push(token); }
        if (meta.has(token)) score += weight * 0.7;
      }
      if (!score) continue;
      if (/\[D\d+\]/.test(ref.quote) && !/d\d+/.test(query)) score *= 0.55;
      if (ref.section === intent) score *= 1.6;
      if (intent === '主要结果' && /\d/.test(ref.quote)) score *= 1.08;
      if (score > (best.get(ref.id)?.score || 0)) best.set(ref.id, { ...ref, matched, score });
    }
    const ranked = [...best.values()].sort((a, b) => b.score - a.score);
    // Suppress incidental matches, e.g. a background citation mentioning just one query term.
    return ranked.filter(hit => hit.score >= ranked[0].score * 0.15);
  }
  function compare(a, b) {
    const docs = [paper(a), paper(b)];
    if (!docs[0] || !docs[1] || a === b) throw new Error('请选择两篇不同的文献。');
    const same = docs[0].metric === docs[1].metric;
    return { same, columns: docs.map(doc => ({ doc, refs: doc.pages.map(([, text], i) => extract(doc, i + 1, 0, text.length)) })) };
  }

  // Deliberately small dialect: one plain header and a rectangular body of finite decimals.
  function parseCSV(raw) {
    if (raw.length > 12000) throw new Error('最多输入 12,000 个字符。');
    const lines = raw.trim().split(/\r\n?|\n/);
    if (lines.length < 3 || lines.length > 201) throw new Error('需要一行表头和 2–200 行数据。');
    const [header, ...body] = lines.map(line => line.split(',').map(v => v.trim()));
    if (header.length < 2 || header.length > 6) throw new Error('请用英文逗号分隔 2–6 列。');
    if (new Set(header).size !== header.length || header.some(v => !/^[\p{L}\d][\p{L}\d ()._%°℃²³/·-]{0,29}$/u.test(v)))
      throw new Error('表头不能重复，需以文字或数字开头，限 30 字，不支持引号或公式。');
    const rows = body.map((row, i) => {
      if (row.length !== header.length) throw new Error(`第 ${i + 2} 行列数与表头不符。`);
      return row.map((value, j) => {
        if (!/^[+-]?(?:\d+(?:\.\d{1,4})?|\.\d{1,4})$/.test(value) || Math.abs(Number(value)) > 1e9)
          throw new Error(`第 ${i + 2} 行第 ${j + 1} 列需要数字（绝对值 ≤ 10⁹，最多 4 位小数）。`);
        return Number(value);
      });
    });
    if (rows.some((row, i) => i && row[0] <= rows[i - 1][0])) throw new Error('首列作为横轴，数值须严格递增。');
    return { header, rows };
  }
  const format = n => String(Number(n.toFixed(4)));
  function summarize(data, column) {
    const { rows, header } = data;
    if (!Number.isInteger(column) || column < 1 || column >= header.length) throw new Error('请选择数值列。');
    const values = rows.map(row => row[column]);
    const n = values.length, min = Math.min(...values), max = Math.max(...values);
    const mean = values.reduce((a, b) => a + b, 0) / n;
    const delta = values[n - 1] - values[0];
    const trend = min === max ? '保持不变' : values.every((v, i) => !i || v >= values[i - 1]) ? '单调不减' :
      values.every((v, i) => !i || v <= values[i - 1]) ? '单调不增' : '有升有降';
    const caption = `图 1　${header[column]} 随 ${header[0]} 的变化。横轴从 ${rows[0][0]} 到 ${rows[n - 1][0]}，纵轴${trend}，起点为 ${values[0]}，终点为 ${values[n - 1]}，净变化为 ${format(delta)}。共 ${n} 个数据点，算术均值为 ${format(mean)}，范围为 ${min} 至 ${max}。`;
    return { n, min, max, mean, delta, trend, caption };
  }
  const sample = library[0].rows.map(row => row.join(',')).join('\n');
  return { paper, links, search, verified, compare, sample, parseCSV, summarize, format };
})();
