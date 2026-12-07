"""Isolated, version-negotiated stdio client for the open-source Codex app server.

The desktop never reads the user's existing Codex authentication or thread store.
Server requests remain pending until the desktop supplies the user's answer.
"""
from __future__ import annotations

from collections import deque
from concurrent.futures import Future
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import threading


def find_codex():
    candidate = os.environ.get("CODEX_CLI_PATH") or shutil.which("codex")
    if candidate and Path(candidate).is_file() and (os.name != "nt" or Path(candidate).suffix.lower() == ".exe"):
        return candidate
    if os.name == "nt":
        try:
            result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                "Get-AppxPackage -Name OpenAI.Codex | Select-Object -ExpandProperty InstallLocation"],
                capture_output=True, text=True, timeout=8, creationflags=subprocess.CREATE_NO_WINDOW)
            for location in result.stdout.splitlines():
                binary = Path(location.strip()) / "app/resources/codex.exe"
                if binary.is_file():
                    return str(binary)
        except (OSError, subprocess.TimeoutExpired):
            pass
    return ""


class CodexRpcError(RuntimeError):
    pass


class CodexRuntime:
    def __init__(self, home: Path, on_event=None, executable: str = "", command=None):
        self.home = Path(home).resolve()
        self.executable = executable or find_codex()
        self.command = command or ([self.executable, "app-server", "--listen", "stdio://"] if self.executable else [])
        self.on_event = on_event or (lambda event: None)
        self.process = None
        self.info = None
        self.lock = threading.RLock()
        self.start_lock = threading.Lock()
        self.write_lock = threading.Lock()
        self.pending = {}
        self.requests = {}
        self.sequence = 0
        self.stderr = deque(maxlen=40)
        self.events = queue.Queue()
        self.closing = False
        self.dispatcher = threading.Thread(target=self._dispatch, daemon=True, name="codex-events")
        self.dispatcher.start()

    def _dispatch(self):
        while True:
            event = self.events.get()
            try:
                if event is None:
                    return
                self.on_event(event)
            except Exception as exc:
                self.stderr.append("Event handler: " + str(exc))
            finally:
                self.events.task_done()

    def start(self):
        with self.start_lock:
            return self._start()

    def _start(self):
        with self.lock:
            if self.process and self.process.poll() is None and self.info:
                return self.info
            if not self.command:
                raise CodexRpcError("未找到 Codex CLI，请在引擎设置中选择 codex.exe")
            self.home.mkdir(parents=True, exist_ok=True)
            env = {**os.environ, "CODEX_HOME": str(self.home)}
            self.closing = False
            if not self.dispatcher.is_alive():
                self.events = queue.Queue()
                self.dispatcher = threading.Thread(target=self._dispatch, daemon=True, name="codex-events")
                self.dispatcher.start()
            self.process = subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", bufsize=1,
                env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.reader = threading.Thread(target=self._read, args=(self.process,), daemon=True, name="codex-rpc")
            self.reader.start()
            self.error_reader = threading.Thread(target=self._read_errors, args=(self.process,), daemon=True)
            self.error_reader.start()
        try:
            info = self.call("initialize", {"clientInfo": {"name": "research_assistant", "title": "Research Assistant", "version": "0.15.0"},
                                            "capabilities": {"experimentalApi": True}}, timeout=30, initialize=True)
            self.notify("initialized", {})
            self.info = info
            return info
        except Exception:
            self.close()
            raise

    def _read_errors(self, process):
        for line in process.stderr:
            self.stderr.append(line.strip()[:1000])

    def _read(self, process):
        try:
            for line in process.stdout:
                try:
                    message = json.loads(line)
                except (ValueError, TypeError):
                    continue
                if "method" in message:
                    if "id" in message:
                        with self.lock:
                            self.requests[str(message["id"])] = message
                    elif message["method"] == "serverRequest/resolved":
                        with self.lock:
                            self.requests.pop(str(message.get("params", {}).get("requestId")), None)
                    self.events.put(message)
                elif "id" in message:
                    with self.lock:
                        future = self.pending.pop(str(message["id"]), None)
                    if future and not future.done():
                        if "error" in message:
                            future.set_exception(CodexRpcError(message["error"].get("message", "Codex 请求失败")))
                        else:
                            future.set_result(message.get("result", {}))
        finally:
            with self.lock:
                if process is not self.process:
                    return
                pending = list(self.pending.values())
                self.pending.clear()
                self.requests.clear()
                self.info = None
            for future in pending:
                if not future.done():
                    future.set_exception(CodexRpcError("Codex 引擎已断开"))
            if not self.closing:
                self.events.put({"method": "runtime/disconnected", "params": {"message": "Codex 引擎已断开，可重新连接"}})

    def _send(self, payload):
        with self.write_lock:
            if not self.process or self.process.poll() is not None:
                raise CodexRpcError("Codex 引擎尚未启动")
            self.process.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
            self.process.stdin.flush()

    def call(self, method: str, params=None, timeout=40, initialize=False):
        if self.closing and not initialize:
            raise CodexRpcError("Codex 引擎已关闭，请重新连接")
        if not initialize and not self.info:
            self.start()
        with self.lock:
            self.sequence += 1
            ident = "research-" + str(self.sequence)
            future = Future()
            self.pending[ident] = future
        try:
            self._send({"id": ident, "method": method, "params": params or {}})
            return future.result(timeout=timeout)
        finally:
            with self.lock:
                self.pending.pop(ident, None)

    def notify(self, method, params=None):
        self._send({"method": method, "params": params or {}})

    def respond(self, ident: str, result=None, error=None):
        with self.lock:
            request = self.requests.pop(str(ident), None)
        if request is None:
            raise CodexRpcError("审批已失效或已被处理")
        payload = {"id": request["id"]}
        payload["error" if error else "result"] = error or result or {}
        self._send(payload)

    def close(self):
        self.closing = True
        process = self.process
        if process and process.poll() is None:
            try:
                process.stdin.close()
                process.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
        self.info = None
        reader = getattr(self, "reader", None)
        if reader and reader is not threading.current_thread():
            reader.join(timeout=3)
        error_reader = getattr(self, "error_reader", None)
        if error_reader and error_reader is not threading.current_thread():
            error_reader.join(timeout=3)
        if process:
            for pipe in (process.stdin, process.stdout, process.stderr):
                if pipe:
                    try:
                        pipe.close()
                    except OSError:
                        pass
        if self.dispatcher is not threading.current_thread() and self.dispatcher.is_alive():
            self.events.join()
            self.events.put(None)
            self.dispatcher.join(timeout=3)

    def status(self):
        return {"available": bool(self.command), "running": bool(self.process and self.process.poll() is None and self.info),
                "executable": self.executable, "home": str(self.home), "server": self.info}
