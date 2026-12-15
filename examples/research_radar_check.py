"""Subscription privacy, refresh and recovery with a disposable store."""
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from harness.desktop import DesktopStore
from harness.research_radar import ResearchRadarMixin


class Radar(ResearchRadarMixin):
    def __init__(self, path):
        self.store = DesktopStore(path)
        self._lock = threading.RLock()
        self._init_radar()
        self.rows = []
        self.hits = 0

    def _interest_library(self):
        return [{'title':'Graph research','text':'Graph attention networks', 'id':'a','arxiv_id':'2401.10001'}]

    def _arxiv_candidates(self, topic, newest, cancel):
        self.hits += 1
        return [dict(id=i,title='Graph attention '+i,abstract='Graph networks attention',published='2026-01-01') for i in self.rows]


class RadarCheck(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.b = Radar(temp.name)
        self.cancel = self.b._radar_stop
        self.addCleanup(self.cancel.set)

    def test_disabled_and_invalid_are_offline(self):
        b=self.b
        self.assertFalse(b.research_radar_save('',7,True)['ok'])
        self.assertFalse(b.research_radar_save('test',0,True)['ok'])
        self.assertTrue(b.research_radar_save('graph',7,False)['ok'])
        self.assertFalse(b._radar_refresh(self.cancel,scheduled=True))
        self.assertEqual(b.hits,0)

    def test_periodic_preserves_query_and_deduplicates(self):
        b=self.b
        b.store.write('research_candidates',{'query':'manual search'})
        b.rows=['2401.10001','2401.10002v2','2401.10002v1']
        b.research_radar_save('graph',1,True)
        self.assertTrue(b._radar_refresh(self.cancel,scheduled=True))
        self.assertFalse(b._radar_refresh(self.cancel,scheduled=True))
        row=b.research_radar()['digest']
        self.assertEqual(row['new_count'],1)
        self.assertIn('Graph research',row['items'][0]['why'])
        self.assertTrue(b._radar_refresh(self.cancel))
        self.assertEqual(b.research_radar()['digest']['new_count'],0)
        self.assertEqual(b.store.read('research_candidates',{})['query'],'manual search')
        self.assertFalse(b._radar_refresh(self.cancel,scheduled=True))

    def test_stale_response_and_offline(self):
        b=self.b
        b.rows=['2401.12345']
        b.research_radar_save('graph',7,False)
        b._radar_refresh(self.cancel)
        with patch.object(b,'_arxiv_candidates',side_effect=TimeoutError('private response text')):
            b._radar_refresh(self.cancel)
        self.assertEqual(len(b.research_radar()['digest']['items']),1)
        self.assertNotIn('private',b.research_radar()['digest']['error'])
        def changed(*args):
            b.research_radar_save('other',7,False)
            return []
        with patch.object(b,'_arxiv_candidates',side_effect=changed):
            self.assertFalse(b._radar_refresh(self.cancel))
        self.assertNotIn('items',b.research_radar()['digest'])

if __name__=='__main__':unittest.main()
