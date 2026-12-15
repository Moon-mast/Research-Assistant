"""Offline contest acceptance. Run with python -I -B and the read-only PDF directory.

UTF-8 Markdown goes to stdout; progress goes to stderr. No model or UI is started.
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
import hashlib
from importlib.metadata import version
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]
PAGE_LIMIT = 32
TEXT = '1706.03762v1.pdf'
SCAN = '1706.03762v1_img.pdf'
BOOK = 'UnderstandingDeepLearning_02_09_26_C.pdf'
BERT = 'N19-1423.pdf'
QUESTIONS = ('训练使用了什么 GPU？', '优化器 Adam 的参数是什么？', 'English German BLEU score',
             'multi-head attention', 'learning rate warmup schedule')


def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def snapshot(folder):
    state = {}
    for path in sorted(folder.iterdir(), key=lambda p: p.name.casefold()):
        if path.suffix.casefold() == '.pdf' and path.is_file():
            info = path.stat()
            state[path.name] = (info.st_size, info.st_mtime_ns, sha256(path))
    return state


def cell(value):
    return ' '.join(str(value).split()).replace('|', r'\|').replace('<', '&lt;')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_navigation(paper, copy):
    from harness.paper_navigation import navigation

    nav = navigation(paper, copy)
    pages = defaultdict(bytearray)
    for block in paper['blocks']:
        pages[block['page']].extend(block['text'].encode('utf-16-le'))
    for anchor in [*nav['headings'], *nav['references'].values()]:
        page, offset = anchor['page'], anchor['offset']
        require(1 <= page <= paper['pages'], '导航页越界')
        if offset is not None:
            data = pages[page]
            require(0 <= offset * 2 < len(data), '导航偏移越界')
            require(data[2*offset:].decode('utf-16-le').strip(), '导航落在空白处')
    return nav


def check_quote(blocks, ident, hit):
    block = blocks[ident, hit['block_id']]
    require(hit['page'] == block['page'] and hit['quote'].strip() and hit['quote'] in block['text'],
            '引句无法回到对应页及原始块')


def lookup(papers, question, cache, blocks):
    from harness.research_retrieval import hybrid_evidence

    *_, trace = hybrid_evidence(papers, question, 1, PAGE_LIMIT, limit=6000,
                                compare=len(papers) > 1, cache=cache, per_paper=4)
    hits = trace['hits']
    require({h['paper_id'] for h in hits} == {p['id'] for p in papers}, '检索缺失来源')
    for hit in hits:
        require(1 <= hit['page'] <= PAGE_LIMIT, '检索页越界')
        check_quote(blocks, hit['paper_id'], hit)
    return trace


def probe(paper, cache, blocks):
    # Choose the source before searching, without inspecting the ranking or filename.
    from harness.research_core import _body_parts

    for block, text in _body_parts(paper, 2, PAGE_LIMIT):
        match = re.search(r'\b[A-Za-z]{4,}(?:\s+[A-Za-z]{3,}){3}\b', text)
        if match:
            question = cell(match[0])
            break
    else:
        # Still exercise retrieval on short or non-English documents.
        question = '研究方法与实验结果 methods results'
        trace = lookup([paper], question, cache, blocks)
        raise ValueError(f"无四词探针；通用查询返回 {len(trace['hits'])} 条，未计入原块回查")
    trace = lookup([paper], question, cache, blocks)
    hits = trace['hits']
    require(any(h['bm25'] > 0 and h['vector'] > 0 and h['rrf'] > 0 for h in hits), '无双路融合证据')
    rank = next((i for i, h in enumerate(hits, 1) if h['block_id'] == block['id']
                 and question.casefold() in cell(h['quote']).casefold()), None)
    return question, block['page'], rank, trace


def graph_summary(label, papers, blocks):
    from harness.research_graph import citation_network

    graph = citation_network(papers)
    nodes, edges = graph['nodes'], graph['edges']
    ids = {p['id'] for p in papers}
    require({n['id'] for n in nodes} == ids and len(nodes) == len(ids), '图节点不一致')
    for edge in edges:
        require(edge['source'] != edge['target'] and edge['target'] in ids and edge['source'] in ids,
                '图谱边端点无效')
        check_quote(blocks, edge['source'], edge)
    kinds = Counter(e['match'] for e in edges)
    isolated = sum(not (n['in_degree'] or n['out_degree']) for n in nodes)
    print(f"| {label} | {len(nodes)} | {graph['reference_coverage']} | {len(edges)} | "
          f"{kinds['title']} / {kinds['arxiv_id']} | {len(graph['components'])} | {isolated} | "
          f"{len(graph['core_ids'])} |")


def exercise(bridge, folder, before, issues):
    from harness.research_retrieval import RetrievalCache

    records, blocks, totals = {}, {}, Counter()
    cache = RetrievalCache()
    print('\n## 逐份实测\n')
    print('| PDF | 页 | 原生 / OCR / 无文本 | OCR 尝试 / 出错 | 字符 | 导航来源 | 标题 / 编号引用 | 检索词（来源页） | Top 4 名次 |')
    print('|---|---:|---:|---:|---:|---|---:|---|---:|')
    for i, (name, (_, _, digest)) in enumerate(before.items(), 1):
        print(f'[{i}/{len(before)}] {name}', file=sys.stderr, flush=True)
        attempted = []

        def progress(page, total, ocr):
            if ocr:
                attempted.append(page)

        try:
            result = bridge.paper_import(str(folder / name), research=True, progress=progress)
            require(result['ok'], result.get('msg', '导入失败'))
            paper = bridge._paper_record(result['id'])
            copy = bridge.store.root / 'paper-files' / (paper['id'] + '.pdf')
            require(digest == paper['sha256'] == sha256(copy), '原件、记录、副本摘要不一致')
            native = {b['page'] for b in paper['blocks'] if b['text_source'] == 'native' and b['text'].strip()}
            ocr = {b['page'] for b in paper['blocks'] if b['text_source'] == 'ocr' and b['text'].strip()}
            blank = set(paper['blank_pages'])
            pages = paper['pages']
            require(ocr == set(paper['ocr_pages']) and native | ocr | blank == set(range(1, pages + 1))
                    and len(native) + len(ocr) + len(blank) == pages, '页来源不一致')
            records[name] = paper
            blocks.update({(paper['id'], b['id']): b for b in paper['blocks']})
        except Exception as exc:
            issues.append(f'{name} 导入或正文校验：{exc}')
            print(f'| {cell(name)} | 失败 | — | {len(attempted)} / — | — | — | — | — | — |')
            continue
        errors = paper['ocr_errors']
        if errors:
            issues.append(f"{name} OCR 出错页 {[e['page'] for e in errors]}：{errors[0]['error'][:180]}")
        totals.update(pages=pages, native=len(native), ocr=len(ocr), blank=len(blank), attempts=len(attempted),
                      errors=len(errors), chars=paper['chars'], scope=min(pages, PAGE_LIMIT))
        source = anchors = query = rank = '—'
        try:
            nav = check_navigation(paper, copy)
            source = nav['source']
            headings, refs = len(nav['headings']), len(nav['references'])
            anchors = f'{headings} / {refs}'
            totals.update(nav=1, headings=headings, refs=refs, has_heading=bool(headings),
                          page_only=sum(h['offset'] is None for h in nav['headings']))
        except Exception as exc:
            issues.append(f'{name} 导航：{exc}')
        try:
            question, page, found, trace = probe(paper, cache, blocks)
            query, rank = f'{question}（p.{page}）', found or '未中'
            totals.update(search=1, hits=len(trace['hits']), lsa=trace['latent_indexes'],
                          top1=found == 1, top4=found is not None)
        except Exception as exc:
            issues.append(f'{name} 混合检索：{exc}')
        print(f"| {cell(name)} | {pages} | {len(native)} / {len(ocr)} / {len(blank)} | "
              f"{len(attempted)} / {len(errors)} | {paper['chars']} | {source} | {anchors} | {query} | {rank} |",
              flush=True)

    t = totals
    print(f"\n导入并核对副本 {len(records)}/{len(before)} 份，共 {t['pages']} 页、{t['chars']} 字符。"
          f"原生 {t['native']} 页，尝试 OCR {t['attempts']} 页、采用 {t['ocr']} 页、报错 {t['errors']} 页，"
          f"无文本 {t['blank']} 页。OCR 结果按实际采用的文本来源统计，未测字错率。")
    print(f"\n导航调用及锚点范围检查完成 {t['nav']} 份，{t['has_heading']} 份有标题；共 {t['headings']} 个标题"
          f"（其中 {t['page_only']} 个仅定位到页）、{t['refs']} 个可定位编号引用。未测试界面点击或人工核对标题语义。")
    print(f"\n每份检索第 1–{PAGE_LIMIT} 页（不足则到末页），范围合计 {t['scope']} 页，不代表逐页召回。"
          f"取第 2 页起正文首个连续四英文词组（首词至少 4 字母，其余至少 3）检索。"
          f"BM25、子词向量和 RRF 同时有正分的文档 {t['search']} 份，其中启用本地 LSA {t['lsa']} 份；"
          f"核对 {t['hits']} 条引句。原块且引句含词组（忽略大小写、折叠空白）Top 1 命中 {t['top1']}、"
          f"Top 4 命中 {t['top4']}，分母为 {len(before)}。这是原文回查，不是独立标注的问答准确率。")

    print('\n## 局部引用图谱\n')
    print('| 范围 | 节点 | 有参考段 | 边 | 标题 / arXiv ID | 弱连通分量 | 孤立 | 核心候选 |')
    print('|---|---:|---:|---:|---:|---:|---:|---:|')
    for label, excluded in [('所有成功导入文件', set()), ('排除扫描副本与教材', {SCAN, BOOK})]:
        try:
            papers = {p['id']: p for name, p in records.items() if name not in excluded}
            require(papers, '无可用节点')
            graph_summary(label, list(papers.values()), blocks)
        except Exception as exc:
            issues.append(f'{label} 图谱：{exc}')
    print('\n按文件内容标识建图，不合并不同版本。核对边两端及来源页、块、逐字引句；仅匹配参考文献区，未命中不等于未引用。')

    print('\n## 示例召回\n')
    print('| 文件 | 查询 | 返回页（排名顺序） | 首条块 | 首条预览节选 |')
    print('|---|---|---|---|---|')
    examples = [([name], q) for name in (TEXT, SCAN) for q in QUESTIONS]
    examples.append(([TEXT, BERT], '比较两篇论文的 Transformer encoder architecture'))
    for names, question in examples:
        try:
            hits = lookup([records[n] for n in names], question, cache, blocks)['hits']
            for name in names:
                selected = [h for h in hits if h['paper_id'] == records[name]['id']]
                first = selected[0]
                pages = ', '.join(str(h['page']) for h in selected)
                start = max(0, first['focus'] - 55)
                excerpt = cell(first['quote'][start:start + 125])
                print(f"| {name} | {question} | {pages} | {first['block_id']} | {excerpt} |")
        except Exception as exc:
            issues.append(f'{names} {question}：{exc}')
    print('\n示例同样限页，每篇最多四段；节选取首条焦点附近并折叠空白。只检查引句可溯源，不以候选返回代替相关性或答案判定。')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path, help='官方 PDF 样本目录（只读）')
    args = parser.parse_args()
    if not sys.flags.isolated or not sys.dont_write_bytecode:
        parser.error('请使用 python -I -B 运行')
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    blocked = []

    def offline(event, args):
        if event in {'socket.connect', 'socket.sendto', 'socket.sendmsg', 'socket.getaddrinfo',
                     'socket.gethostbyname', 'socket.gethostbyaddr', 'socket.getnameinfo'}:
            blocked.append(event)
            raise PermissionError(f'禁止联网：{event}')

    sys.addaudithook(offline)
    folder = args.directory.resolve(strict=True)
    started = monotonic()
    before = snapshot(folder)
    if len(before) != 27:
        parser.error(f'需要 27 份 PDF，实际 {len(before)} 份')
    issues = []
    print('# 第一阶段：官方 PDF 离线验收\n')
    print(f"{datetime.now().astimezone().isoformat(timespec='seconds')} · Python {sys.version.split()[0]} · "
          + ' · '.join(f'{p} {version(p)}' for p in ('pypdf', 'pypdfium2', 'Pillow', 'numpy')))
    try:
        with TemporaryDirectory(prefix='contest-corpus-') as temp:
            root = Path(temp)
            os.environ.update(HARNESS_DESKTOP_HOME=temp, HARNESS_ENV_FILE=str(root / 'unused.env'),
                              OPENBLAS_NUM_THREADS='1')
            sys.path.insert(0, str(ROOT))
            from assistant_web import Bridge
            from harness.desktop import DesktopStore

            bridge = Bridge(DesktopStore(root))
            try:
                exercise(bridge, folder, before, issues)
            finally:
                bridge._shutdown()
    finally:
        after = snapshot(folder)
        changed = [n for n in sorted(before.keys() | after.keys()) if before.get(n) != after.get(n)]
        if changed:
            issues.append(f'原件清单或属性发生变化：{changed}')
        if blocked:
            issues.append(f'拒绝网络操作：{Counter(blocked)}')
        print('\n## 隔离与校验\n')
        manifest = ''.join(f'{digest}  {name}\n' for name, (_, _, digest) in before.items())
        print(f'临时 DesktopStore；科研导入、导航和图谱不限页。Python 网络审计拦截 {len(blocked)} 次；'
              f'仅使用本机 Windows OCR，不调用模型。前后比较 PDF 文件名、字节数、mtime_ns 和 SHA-256，'
              f'差异 {len(changed)} 项。用时 {monotonic() - started:.1f} 秒。')
        print(f'\n运行前样本清单 SHA-256：`{hashlib.sha256(manifest.encode()).hexdigest()}`'
              '（按文件名 casefold 排序，每行内容摘要、两个空格、文件名、LF，UTF-8）。')
        print(f'\n异常 {len(issues)} 项。')
        for message in issues:
            print('- ' + cell(message))
    return int(bool(issues))


if __name__ == '__main__':
    raise SystemExit(main())
