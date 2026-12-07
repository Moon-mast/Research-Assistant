"""Start only the bundled, explicitly selected local paper model."""
from pathlib import Path
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
import uuid

MODEL='paper-assistant-1.5b'
BASE='http://127.0.0.1:18080/v1'
_LOCK=threading.Lock()

def ready():
    try:
        with urllib.request.urlopen(BASE+'/models',timeout=1) as response:
            return any(row.get('id')==MODEL for row in json.load(response).get('data',[]))
    except (OSError,ValueError):return False

def start(config):
    if config.model!=MODEL or config.base_url.rstrip('/')!=BASE:return None
    with _LOCK:
        if ready():return None
        anchor=Path(sys.executable).resolve().parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parent.parent
        folder=next((p/'models'/MODEL for p in (anchor,*anchor.parents) if (p/'models'/MODEL/'paper-server.exe').is_file()),None)
        if folder is None:raise RuntimeError('找不到 models/paper-assistant-1.5b/paper-server.exe')
        token=uuid.uuid4().hex
        logs=folder/'logs';logs.mkdir(exist_ok=True)
        with (logs/'app-startup.log').open('ab') as stream:
            process=subprocess.Popen([str(folder/'paper-server.exe')],cwd=folder,env={**os.environ,'PAPER_MODEL_SHUTDOWN_TOKEN':token},stdout=stream,stderr=stream,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        for _ in range(60):
            if ready():return (process,token) if process.poll() is None else None
            if process.poll() is not None:raise RuntimeError('本地论文模型启动失败，请查看 models/paper-assistant-1.5b/logs/app-startup.log')
            time.sleep(.5)
        process.terminate();raise RuntimeError('本地论文模型启动超时')

def stop(owned):
    if not owned:return
    process,token=owned
    if process.poll() is not None:return
    try:
        request=urllib.request.Request('http://127.0.0.1:18080/_shutdown',data=b'{}',headers={'X-Local-Shutdown':token})
        with urllib.request.urlopen(request,timeout=5):pass
        process.wait(timeout=15)
    except (OSError,subprocess.TimeoutExpired):pass
