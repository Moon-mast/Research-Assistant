(function () {
  'use strict';
  const $ = id => document.getElementById(id);
  function el(tag, text, className) {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function chartSelect(button) {
    const existing = $('researchChartType');
    if (existing) return existing;
    const hint = button.previousElementSibling;
    if (hint && hint.matches('p.sub') && hint.textContent.includes('CSV')) {
      hint.textContent = 'UTF-8 CSV，首行为列名，第一列为标签，其后为数值。最多 4 MB、50000 行。图中展示前 30 行和前五个数值列，全表统计与图注可随图导出 PDF / Word。';
    }
    const row = el('div', '', 'research-actions');
    const label = el('label', '图表类型 ');
    const select = el('select', '', 'gx-in');
    select.id = 'researchChartType';
    select.add(new Option('自动选择', 'auto'));
    select.add(new Option('柱状图', 'bar'));
    select.add(new Option('折线图', 'line'));
    label.append(select);
    button.before(row);
    row.append(label, button);
    row.after(el('p', '自动选择：严格有序的数字或日期用折线图，其他标签用柱状图。横轴按原始行序等距排列。', 'sub'));
    return select;
  }

  function showDiff(box, result) {
    const {left, right, counts, changes, total} = result;
    const close = el('button', '收起差异');
    close.type = 'button';
    close.onclick = () => { box.hidden = true; box.replaceChildren(); };
    const header = el('div', '', 'research-actions');
    header.append(el('b', '版本差异 · A → B'), close);
    box.replaceChildren(header);
    for (const [side, paper] of [['A', left], ['B', right]]) {
      const version = paper.version ? ' v' + paper.version : '';
      box.append(el('p', `${side} · ${paper.title}${version}（${paper.pages} 页，${paper.text_pages} 页有文本）`));
    }
    box.append(el('p', result.note, 'sub'));
    const stats = `新增 ${counts.added} · 删除 ${counts.removed} · 修改 ${counts.changed} · 页码变化 ${counts.moved} · 未变 ${counts.unchanged}`;
    box.append(el('b', '文本块：' + stats));
    if (!total) box.append(el('p', '可比较的文本块及其页码未发现差异。'));
    if (result.truncated) box.append(el('p', `共 ${total} 处差异，仅显示前 ${changes.length} 处。`, 'sub'));
    const list = el('div');
    list.style.maxHeight = '44vh';
    list.style.overflow = 'auto';
    const names = {added: '新增', removed: '删除', changed: '修改', moved: '文本相同，页码变化'};
    changes.forEach((change, index) => {
      const card = el('div', '', 'research-summary-card');
      card.append(el('b', `${index + 1}. ${names[change.kind]}`));
      for (const [side, part] of [['A', change.left], ['B', change.right]]) {
        if (part) card.append(el('p', `${side} 第 ${part.page} 页 · ${part.block_id}：${part.text}`));
      }
      list.append(card);
    });
    box.append(list);
    box.hidden = false;
  }

  window.createChartVersions = function ({call, selected, toast, openReport, refresh}) {
    const csv = $('researchCsv');
    if (csv) {
      const select = chartSelect(csv);
      csv.onclick = async function () {
        csv.disabled = select.disabled = true;
        try {
          const result = await call('research_csv_choose', select.value === 'auto' ? [] : [select.value]);
          if (result.report_id) {
            await refresh();
            await openReport(result.report_id);
          }
        } catch (error) { toast(error.message); }
        finally { csv.disabled = select.disabled = false; }
      };
    }

    const library = $('researchLibrary');
    if (!library) return;
    let button = $('researchVersionDiff'), box = $('researchVersionDiffResult');
    if (!button) {
      button = el('button', '比较版本差异');
      button.type = 'button';
      button.id = 'researchVersionDiff';
      const row = el('div', '', 'research-actions');
      row.append(button, el('span', '按顺序勾选两篇论文，比较正文和页码，不删除或覆盖版本。', 'sub'));
      box = el('div', '', 'research-summary-card');
      box.id = 'researchVersionDiffResult';
      box.style.overflowWrap = 'anywhere';
      box.hidden = true;
      library.before(row, box);
      library.addEventListener('change', () => { box.hidden = true; box.replaceChildren(); });
    }
    button.onclick = async function () {
      if (selected.size !== 2) return toast('请先勾选两篇不同的论文');
      const ids = Array.from(selected);
      button.disabled = true;
      box.hidden = true;
      try {
        const result = await call('research_version_diff', ids);
        const current = Array.from(selected);
        if (current.length === 2 && ids.every((id, i) => id === current[i])) showDiff(box, result);
      } catch (error) { toast(error.message); }
      finally { button.disabled = false; }
    };
  };
})();
