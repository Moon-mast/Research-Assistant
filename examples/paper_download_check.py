"""Offline network-failure regression tests; no real papers modified."""
import sys,unittest,tempfile,threading
from pathlib import Path
from io import BytesIO
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from harness.research_network import download_pdf

class Response(BytesIO):
    def __init__(self,data,expected=None):
        super().__init__(data);self.headers={'Content-Length':str(len(data) if expected is None else expected)}

class DownloadCheck(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'paper.pdf';self.cancel=Mock();self.cancel.is_set.return_value=False;self.cancel.wait.return_value=False
    def test_read_timeout_retries_on_alternate_host(self):
        broken=Response(b'%PDF-partial');broken.read1=Mock(side_effect=[b'%PDF-partial',TimeoutError('The read operation timed out')])
        opener=Mock();opener.open.side_effect=[broken,Response(b'%PDF-complete')]
        self.assertTrue(download_pdf('1706.03762',self.path,opener,self.cancel))
        self.assertEqual(self.path.read_bytes(),b'%PDF-complete')
        self.assertIn('export.arxiv.org',opener.open.call_args.args[0].full_url)
    def test_truncated_content_is_not_accepted(self):
        opener=Mock();opener.open.side_effect=[Response(b'%PDF-short',100),Response(b'%PDF-good')]
        self.assertTrue(download_pdf('1706.03762',self.path,opener,self.cancel))
        self.assertEqual(self.path.read_bytes(),b'%PDF-good')
    def test_exhausted_retries_cleanup_and_actionable_error(self):
        opener=Mock();opener.open.side_effect=TimeoutError('The read operation timed out')
        self.path.write_bytes(b'old')
        with self.assertRaisesRegex(OSError,'官方备用地址'):download_pdf('1706.03762',self.path,opener,self.cancel)
        self.assertEqual(opener.open.call_count,3);self.assertFalse(self.path.exists())
    def test_cancel_no_request_and_no_partial_file(self):
        self.cancel.is_set.return_value=True;self.path.write_bytes(b'partial');opener=Mock()
        self.assertFalse(download_pdf('1706.03762',self.path,opener,self.cancel));opener.open.assert_not_called();self.assertFalse(self.path.exists())
    def test_size_and_non_pdf_do_not_retry(self):
        for response in [Response(b'',101*1024*1024),Response(b'<html>denied</html>')]:
            opener=Mock();opener.open.return_value=response
            with self.assertRaises(ValueError):download_pdf('1706.03762',self.path,opener,self.cancel)
            self.assertEqual(opener.open.call_count,1);self.assertFalse(self.path.exists())

if __name__=='__main__':unittest.main(verbosity=2)
