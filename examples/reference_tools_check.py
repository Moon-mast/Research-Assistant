"""Offline by default; --live checks only fixed public metadata, no PDF or user store."""
import io
import json
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from harness import research_references as refs

LIVE = '--live' in sys.argv
if LIVE:
    sys.argv.remove('--live')

ATOM = b'''<feed xmlns="http://www.w3.org/2005/Atom"><entry>
<id>http://arxiv.org/abs/1706.03762v7</id><title>Attention Is All You Need</title>
<author><name>Ashish Vaswani</name></author><published>2017-06-12</published></entry></feed>'''
DOI = '10.1038/nature14539'
CITATION = 'Vaswani, A. et al. (2017). Attention Is All You Need. NIPS.'


class MemoryBridge(refs.ResearchReferencesMixin):
    def __init__(self):
        self._lock = threading.RLock()
        self._research_search_lock = threading.Lock()
        self._research_last_search = 0
        self._research_jobs = {}
        self.records = {'source': {'id': 'source', 'title': 'Local only', 'blocks': [
            {'page': 1, 'text': 'Private body arXiv:2001.01234\nReferences\n[1] arXiv:1706.03762\n[2] ' + CITATION},
            {'page': 2, 'text': '[3] DOI:' + DOI + '.\n[4] unpublished. Private notes. 2017.\nAppendix A\narXiv:2101.01010'}]}}

    def _research_start(self, action, run, paper_ids=()):
        key = str(len(self._research_jobs))
        job = self._research_jobs[key] = {'action': action, 'cancel': threading.Event()}
        job.update(result=run(job), status='completed')
        return {'ok': True, 'job_id': key}

    def papers_list(self):
        return {'items': list(self.records.values())}

    def _paper_record(self, ident):
        return self.records[ident].copy()

    def paper_import(self, path, **kwargs):
        self.records['new'] = {'id': 'new', 'title': 'PDF'}
        return {'ok': True, 'id': 'new'}

    def _paper_save(self, record):
        self.records[record['id']] = record


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        self.b = MemoryBridge()
        self.rows = self.b.research_references(['source'])['items']
        self.keys = [r['key'] for r in self.rows]

    def test_local_only_and_consent(self):
        self.assertEqual([r['page'] for r in self.rows], [1, 1, 2, 2])
        self.assertIn('reason', self.rows[-1])
        self.assertEqual(self.rows[1]['title'], 'Attention Is All You Need')
        for keys, consent in [([self.keys[0]], 1), (self.keys[:1] * 11, True), (['private body'], True), (self.keys, True)]:
            self.assertFalse(self.b.research_reference_lookup(keys, consent)['ok'])
        self.b.research_references(['source'])
        self.assertFalse(self.b.research_reference_lookup(self.keys[:1], True)['ok'])
        self.assertIn('reason', refs._preview('arXiv:1706.03762 arXiv:2001.01234'))
        self.assertIn('reason', refs._preview('private body without bibliography'))

    def test_exact_match_or_abstain(self):
        with patch.object(refs, 'fetch_metadata', return_value=ATOM) as fetch, patch.object(refs, '_crossref', return_value=[]):
            hit = refs._lookup(self.b, self.rows[1], threading.Event())
            self.assertEqual(hit['status'], 'hit')
            self.assertNotIn('Vaswani', fetch.call_args.args[0])
            self.assertNotIn('NIPS', fetch.call_args.args[0])
            for change, expected in [({'year': '2019'}, 'ambiguous'), ({'author': 'Doe'}, 'ambiguous'),
                                     ({'title': 'Not the same title'}, 'failed')]:
                self.b._research_last_search = 0
                self.assertEqual(refs._lookup(self.b, dict(self.rows[1], **change), threading.Event())['status'], expected)
            self.b._research_last_search = 0
            fetch.side_effect = OSError('offline')
            self.assertEqual(refs._lookup(self.b, self.rows[0], threading.Event())['status'], 'failed')
            cancel = threading.Event(); cancel.set(); fetch.reset_mock()
            refs._lookup(self.b, self.rows[0], cancel)
            fetch.assert_not_called()

    def test_doi_identity_and_no_redirect(self):
        data = {'message': {'DOI': DOI, 'title': ['Deep learning']}}
        with patch.object(refs, 'build_opener') as opener:
            opener.return_value.open.side_effect = lambda *a, **kw: io.BytesIO(json.dumps(data).encode())
            hit = refs._lookup(self.b, self.rows[2], threading.Event())
            self.assertEqual(hit['doi']['doi'], DOI)
            self.assertEqual(opener.return_value.open.call_args.args[0].full_url, 'https://api.crossref.org/works/' + DOI)
            data['message']['DOI'] = '10.1000/wrong'
            self.assertEqual(refs._lookup(self.b, self.rows[2], threading.Event())['status'], 'failed')
        with self.assertRaises(ValueError):
            refs._NoRedirect().redirect_request(None, None, 302, '', {}, 'https://example.org')

    def test_download_is_bound_to_verified_job_and_skips_existing(self):
        keys = self.keys[:1]
        with patch.object(refs, 'fetch_metadata', return_value=ATOM):
            job_id = self.b.research_reference_lookup(keys, True)['job_id']
        download = self.b.research_reference_download
        self.assertFalse(download(job_id, keys)['ok'])
        self.assertFalse(download(job_id, ['1706.03762'], True)['ok'])
        self.b._research_last_search = 0
        with patch.object(refs, 'download_pdf', return_value=True) as pdf:
            self.assertTrue(download(job_id, keys, True)['ok'])
            self.assertEqual(self.b.records['new']['arxiv_id'], '1706.03762')
            self.assertEqual(self.b.records['new']['version'], 7)
            second = download(job_id, keys, True)['job_id']
            self.assertEqual(self.b._research_jobs[second]['result']['skipped'], ['1706.03762v7'])
            pdf.assert_called_once()
            self.assertFalse(pdf.call_args.args[1].parent.exists())
        self.b._research_jobs[job_id]['result']['items'][0]['status'] = 'ambiguous'
        self.assertFalse(download(job_id, keys, True)['ok'])

    @unittest.skipUnless(LIVE, 'explicit --live only')
    def test_public_constants(self):
        cancel = threading.Event()
        self.assertEqual(refs._arxiv({'arxiv': '1706.03762'}, cancel)[0]['title'], 'Attention Is All You Need')
        self.assertEqual(refs._crossref({'doi': DOI}, cancel)[0]['title'], 'Deep learning')


if __name__ == '__main__':
    unittest.main()
