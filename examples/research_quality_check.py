"""Offline checks. Optional argument: official PDF folder (read only, no OCR or store)."""
import copy
from io import BytesIO
import json
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / '.venv/Lib/site-packages')]
from harness.research_core import multi_evidence, validate_report
from harness.research_graph import citation_network
from harness.research_identity import with_paper_identity

SAMPLES = None
STAMP = 'arXiv:1706.03762v1  [cs.CL]  12 Jun 2017'


def paper(name, *pages, **extra):
    return {'id': name, 'title': name, 'blocks': [
        {'id': f'p{i}b{start//3500+1}', 'page': i, 'text': text[start:start+3500]}
        for i, text in enumerate(pages, 1) for start in range(0, len(text), 3500)], **extra}


class Quality(unittest.TestCase):
    def test_identity_is_read_only_and_unambiguous(self):
        p = paper('renamed', 'Attention Is All You Need\nAuthors\nAbstract\n' + 'x'*3600 + '\n' + STAMP,
                  metadata={'title': 'Untitled'}, revision='original')
        original = copy.deepcopy(p)
        result = with_paper_identity(p)
        self.assertEqual((result['arxiv_id'], result['version'], result['research_title']),
                         ('1706.03762', 1, 'Attention Is All You Need'))
        self.assertEqual(p, original)
        self.assertEqual(result['title'], 'renamed')
        self.assertEqual(result['metadata'], p['metadata'])
        self.assertEqual(with_paper_identity(dict(p, arxiv_id='1706.03762', version=0))['version'], 1)
        self.assertEqual(with_paper_identity(dict(p, arxiv_id='1706.03762', version=4))['version'], 4)
        other = with_paper_identity(dict(p, arxiv_id='2201.11903', version=0))
        self.assertEqual((other['arxiv_id'], other['version']), ('2201.11903', 0))
        self.assertEqual(with_paper_identity(paper('file'), filename='2201.11903v6.pdf')['version'], 6)
        self.assertEqual(with_paper_identity(paper('2201.11903v6', arxiv_id='2201.11903', version=0))['version'], 0)
        for text in ['arXiv:1706.03762v1', 'Cited: '+STAMP, 'References\n'+STAMP, STAMP+'\n'+STAMP.replace('v1','v2')]:
            self.assertNotIn('arxiv_id', with_paper_identity(paper('refs-1706.03762v1-copy', text)))
        self.assertNotIn('arxiv_id', with_paper_identity(paper('other', 'Ordinary text', STAMP)))

    def test_reference_boundaries_and_original_quote(self):
        target = paper('opaque', 'Attention Is All You Need\nA. Author\nAbstract\nText\n'+STAMP)
        title = 'Attention is all\nyou need'
        for ref in ['On '+title+'.', title+' for inference.', 'arXiv:1706.037620.', 'arXiv:1706.03762v1a',
                    'Appendix A\n'+title+'.', STAMP]:
            source = paper('source', title+'.\nReferences\n'+ref)
            self.assertFalse(citation_network([source, target])['edges'], ref)
        for ref, kind in [('A. Author. 2017. '+title+'. In Proceedings', 'title'),
                          ('arXiv:1706.03762v3.', 'arxiv_id'), ('arXiv:1706.03762.', 'arxiv_id')]:
            source = paper('source', 'Abstract\n'+title, 'References\n'+'x'*3500+'. '+ref)
            edge, = citation_network([source, target])['edges']
            self.assertEqual((edge['block_id'], edge['page'], edge['match']), ('p2b2', 2, kind))
            self.assertIn(edge['quote'], source['blocks'][-1]['text'])
        short = paper('short', 'Layer Normalization\nJ. Author\nAbstract\nText')
        self.assertFalse(citation_network([short, paper('s', 'References\nOn Layer Normalization in Transformers.')])['edges'])

    def test_budgets_body_priority_and_validation(self):
        papers = [paper(str(i), 'Title\nAbstract\nBrief overview of calibration',
                        'text '*390+'calibration experiment '+str(i)+' measured 92%.',
                        'Calibration ablation results '+str(i)+'：\n'+('数据\\"\n'*350),
                        'References\nCalibration references only.'+'calibration '*50, 'calibration in cited papers') for i in range(3)]
        papers.append(paper('no body', 'References\ncalibration only'))
        for limit in (1500, 2350, 6000):
            sources, chunks, total, scope = multi_evidence(papers, 'calibration', limit=limit, per_paper=2)
            self.assertEqual(total, 16)
            self.assertIn('证据不足', scope)
            self.assertIn('no body', scope)
            for name in ('0', '1', '2'):
                rows = [r for chunk in chunks for r in chunk if r['paper_id'] == name]
                self.assertEqual({r['page'] for r in rows}, {2,3})
                self.assertTrue(any('calibration experiment' in r['text'] for r in rows))
            for chunk in chunks:
                self.assertGreaterEqual(len({r['paper_id'] for r in chunk}), 2)
                self.assertLessEqual(len(json.dumps(chunk, ensure_ascii=False).encode()), limit)
                for row in chunk:
                    block = next(b for b in sources if (b['paper_id'], b['id']) == (row['paper_id'], row['id']))
                    self.assertIn(row['text'], block['text'])
            evidence = [{'paper_id':r['paper_id'], 'block_id':r['id'], 'quote':r['text'][:100]} for r in (chunks[0][0], chunks[0][-1])]
            payload = {'sections':[{'table':{'columns':['test'], 'rows':[{'cells':['x'], 'evidence':evidence}]}}]}
            self.assertEqual(len(validate_report(payload, sources, compare=True)['citations']), 2)
            evidence[1]['quote'] = 'not in the source'
            with self.assertRaises(ValueError):
                validate_report(payload, sources, compare=True)
        with self.assertRaisesRegex(ValueError, '证据不足'):
            multi_evidence(papers, 'calibration', 5, 5)
        sources, _, _, scope = multi_evidence(papers, 'nonexistent', 2, 3, compare=False)
        self.assertTrue(all(2 <= row['page'] <= 3 for row in sources))
        self.assertIn('证据不足', scope)

    def test_official_samples(self):
        if not SAMPLES:
            self.skipTest('pass the PDF folder to run')
        from pypdf import PdfReader
        records = []
        for stem in ['1607.06450v1', '1706.03762v1', '2002.04745v2', 'N19-1423', '2205.14135v2', '2201.11903v6']:
            reader = PdfReader(BytesIO((SAMPLES / (stem+'.pdf')).read_bytes()))
            record = paper('renamed'+str(len(records)), *(page.extract_text().replace('\x00', '') for page in reader.pages),
                           metadata={'title': (reader.metadata or {}).get('/Title', '')})
            records.append(record)
            if re.match(r'^\d', stem):
                identity = with_paper_identity(record)
                self.assertEqual(f"{identity['arxiv_id']}v{identity['version']}", stem)
        graph = citation_network(records)
        self.assertEqual(graph['nodes'][1]['label'], 'Attention Is All You Need')
        self.assertEqual(graph['nodes'][4]['label'], 'FlashAttention: Fast and Memory-Efficient Exact Attention with IO-Awareness')
        self.assertEqual(graph['nodes'][5]['label'], 'Chain-of-Thought Prompting Elicits Reasoning in Large Language Models')
        edges = {(e['source'], e['target']):e for e in graph['edges']}
        self.assertEqual(edges['renamed3','renamed1']['match'], 'title')
        self.assertEqual(edges['renamed1','renamed0']['page'], 10)
        self.assertNotIn(('renamed0', 'renamed1'), edges)
        for edge in edges.values():
            source = next(p for p in records if p['id'] == edge['source'])
            block = next(b for b in source['blocks'] if b['id'] == edge['block_id'])
            self.assertEqual(block['page'], edge['page'])
            self.assertIn(edge['quote'], block['text'])
        sources, chunks, _, _ = multi_evidence(records[1:5], 'attention training', limit=2300)
        for p in records[1:5]:
            self.assertGreaterEqual(len({r['page'] for r in sources if r['paper_id'] == p['id'] and r['page'] > 1}), 2)
        print('Official:', len(graph['nodes']), 'papers,', len(edges), 'edges,', len(chunks), 'comparison batches')


if __name__ == '__main__':
    if len(sys.argv) > 1 and not sys.argv[1].startswith('-'):
        SAMPLES = Path(sys.argv.pop(1))
    unittest.main(verbosity=2)
