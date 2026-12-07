"""Clipboard access only in response to an explicit desktop editing gesture."""
import ctypes
from ctypes import wintypes
import sys
import time
import uuid

def _windows():
    if sys.platform!='win32':raise OSError('系统剪贴板仅支持 Windows')
    user=ctypes.WinDLL('user32',use_last_error=True);kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    user.GetClipboardData.argtypes=[wintypes.UINT];user.GetClipboardData.restype=wintypes.HANDLE
    user.SetClipboardData.argtypes=[wintypes.UINT,wintypes.HANDLE];user.SetClipboardData.restype=wintypes.HANDLE
    user.GetForegroundWindow.restype=wintypes.HWND
    user.OpenClipboard.argtypes=[wintypes.HWND]
    kernel.GlobalAlloc.argtypes=[wintypes.UINT,ctypes.c_size_t];kernel.GlobalAlloc.restype=wintypes.HANDLE
    kernel.GlobalLock.argtypes=[wintypes.HANDLE];kernel.GlobalLock.restype=ctypes.c_void_p
    kernel.GlobalUnlock.argtypes=[wintypes.HANDLE];kernel.GlobalFree.argtypes=[wintypes.HANDLE]
    for _ in range(10):
        if user.OpenClipboard(user.GetForegroundWindow()):return user,kernel
        time.sleep(.02)
    raise OSError('剪贴板正被占用，请重试')

def read_text():
    user,kernel=_windows()
    try:
        handle=user.GetClipboardData(13)
        if not handle:return ''
        pointer=kernel.GlobalLock(handle)
        if not pointer:raise ctypes.WinError(ctypes.get_last_error())
        try:return ctypes.wstring_at(pointer)
        finally:kernel.GlobalUnlock(handle)
    finally:user.CloseClipboard()

def _write_data(data,format):
    user,kernel=_windows();handle=None
    try:
        handle=kernel.GlobalAlloc(0x42,len(data));pointer=kernel.GlobalLock(handle)
        if not pointer:raise ctypes.WinError(ctypes.get_last_error())
        ctypes.memmove(pointer,data,len(data));kernel.GlobalUnlock(handle)
        if not user.EmptyClipboard() or not user.SetClipboardData(format,handle):raise ctypes.WinError(ctypes.get_last_error())
        handle=None
    finally:
        if handle:kernel.GlobalFree(handle)
        user.CloseClipboard()

def write_text(text):_write_data((str(text)+'\0').encode('utf-16-le'),13)

def write_files(paths):
    import struct
    payload=struct.pack('<IiiII',20,0,0,0,1)+('\0'.join(map(str,paths))+'\0\0').encode('utf-16-le')
    _write_data(payload,15)

class ClipboardMixin:
    def clipboard_copy_attachment(self,ident):
        from pathlib import Path
        import re,shutil
        try:
            if not isinstance(ident,str) or not re.fullmatch('[0-9a-f]{32}',ident):raise ValueError('附件标识无效')
            row=next((r for r in self.store.read('attachments',[]) if r['id']==ident),None)
            if not row:raise ValueError('附件不存在')
            source=Path(row['path']).resolve();source.relative_to((self.store.root/'attachments').resolve())
            folder=self.store.root/'clipboard-export'/ident;folder.mkdir(parents=True,exist_ok=True)
            target=folder/Path(row['name']).name
            shutil.copy2(source,target);write_files([target.resolve()]);return {'ok':True}
        except (OSError,ValueError) as exc:return {'ok':False,'msg':str(exc)}
    def clipboard_write_text(self,text):
        try:write_text(text);return {'ok':True}
        except (OSError,ValueError) as exc:return {'ok':False,'msg':str(exc)}

    def clipboard_paste(self,attachments=True):
        try:
            from PIL import ImageGrab,Image
            content=ImageGrab.grabclipboard()
            if isinstance(content,list):
                if not attachments:return {'ok':False,'msg':'请在消息输入框中粘贴文件'}
                return self.attachment_import(content)
            if isinstance(content,Image.Image):
                if not attachments:return {'ok':False,'msg':'请在消息输入框中粘贴截图'}
                folder=self.store.root/'clipboard-staging';folder.mkdir(parents=True,exist_ok=True)
                temp=folder/(uuid.uuid4().hex+'.png')
                try:
                    content.save(temp,format='PNG');return self.attachment_import([str(temp)])
                finally:temp.unlink(missing_ok=True)
            return {'ok':True,'text':read_text()}
        except (OSError,ValueError) as exc:return {'ok':False,'msg':'粘贴失败：'+str(exc)}

    def attachment_import_data(self,name,encoded):
        import base64
        from pathlib import Path
        try:
            if not isinstance(encoded,str) or len(encoded)>28*1024*1024:raise ValueError('附件超过 20 MB')
            data=base64.b64decode(encoded,validate=True)
            if len(data)>20*1024*1024:raise ValueError('附件超过 20 MB')
            filename=Path(str(name).replace('\\','/')).name
            if filename in ('','.','..'):raise ValueError('文件名无效')
            folder=self.store.root/'clipboard-staging'/uuid.uuid4().hex;folder.mkdir(parents=True)
            path=folder/filename
            try:
                path.write_bytes(data);return self.attachment_import([str(path)])
            finally:path.unlink(missing_ok=True);folder.rmdir()
        except (OSError,ValueError) as exc:return {'ok':False,'msg':str(exc)}
