import base64,tempfile,unittest,sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from harness.clipboard import ClipboardMixin
from harness.developer_workspace import DeveloperWorkspaceMixin
from harness.desktop import DesktopStore
from PIL import Image
class Host(ClipboardMixin,DeveloperWorkspaceMixin):pass
class ClipboardCheck(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.host=Host();self.host.store=DesktopStore(self.root/'state')
    def test_unicode_text(self):
        with patch('PIL.ImageGrab.grabclipboard',return_value=None),patch('harness.clipboard.read_text',return_value='中文\ntext'):
            self.assertEqual(self.host.clipboard_paste()['text'],'中文\ntext')
    def test_explorer_file_preserved(self):
        file=self.root/'notes.txt';file.write_text('source',encoding='utf-8')
        with patch('PIL.ImageGrab.grabclipboard',return_value=[str(file)]):
            result=self.host.clipboard_paste();self.assertTrue(result['ok']);self.assertEqual(result['items'][0]['name'],'notes.txt')
        self.assertEqual(file.read_text(),'source')
    def test_image_converted_to_png(self):
        with patch('PIL.ImageGrab.grabclipboard',return_value=Image.new('RGB',(12,8))):
            result=self.host.clipboard_paste();self.assertTrue(result['ok']);self.assertEqual(result['items'][0]['mime'],'image/png')
        self.assertEqual(list((self.host.store.root/'clipboard-staging').iterdir()),[])
    def test_non_composer_rejects_files(self):
        with patch('PIL.ImageGrab.grabclipboard',return_value=['file.txt']):self.assertFalse(self.host.clipboard_paste(False)['ok'])
    def test_drop_data_and_bad_filename(self):
        data=base64.b64encode(b'hello').decode();result=self.host.attachment_import_data('hello.txt',data)
        self.assertTrue(result['ok']);self.assertEqual(result['items'][0]['chars'],5)
        self.assertFalse(self.host.attachment_import_data('..',data)['ok'])
    def test_write_errors_reported(self):
        with patch('harness.clipboard.write_text',side_effect=OSError('busy')):self.assertFalse(self.host.clipboard_write_text('text')['ok'])
    def test_copy_attachment_preserves_original_name(self):
        result=self.host.attachment_import_data('notes.txt',base64.b64encode(b'contents').decode())
        with patch('harness.clipboard.write_files') as write:
            copied=self.host.clipboard_copy_attachment(result['items'][0]['id']);self.assertTrue(copied['ok'])
            path=write.call_args[0][0][0];self.assertEqual(path.name,'notes.txt');self.assertEqual(path.read_bytes(),b'contents')
        self.assertFalse(self.host.clipboard_copy_attachment('../bad')['ok'])
if __name__=='__main__':unittest.main(verbosity=2)
