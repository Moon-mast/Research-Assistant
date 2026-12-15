"""Desktop preferences, explicit long-term memory and bounded Git inspection."""
from __future__ import annotations

import base64
import ctypes
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import uuid


def protect_key(value: str, decrypt: bool = False) -> str:
    """Use Windows DPAPI for keys at rest; never silently fall back to plaintext."""
    if not value:
        return ""
    if sys.platform != "win32":
        raise ValueError("密钥持久化需要 Windows DPAPI")
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]

    raw = base64.b64decode(value) if decrypt else value.encode("utf-8")
    buf = ctypes.create_string_buffer(raw)
    source = Blob(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    target = Blob()
    crypt = ctypes.windll.crypt32
    fn = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    if not fn(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
        raise ctypes.WinError()
    try:
        data = ctypes.string_at(target.data, target.size)
        return data.decode("utf-8") if decrypt else base64.b64encode(data).decode("ascii")
    finally:
        ctypes.windll.kernel32.LocalFree(target.data)


DEFAULTS = {"theme": "system", "font_size": 15, "proactive": True,
            "memory_enabled": True, "workspace": "", "engine": "harness", "access_mode": "request"}


class DesktopStore:
    def __init__(self, root: Path | None = None):
        base = Path(sys.executable).parent / "data" if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent / ".desktop-data"
        self.root = Path(root or os.environ.get("HARNESS_DESKTOP_HOME", base))
        self.lock = threading.RLock()
        self._recover_archive_cleanup()

    def _recover_archive_cleanup(self):
        """Recover only our journaled archive transaction, never project directories."""
        keys = {"conversations", "tasks", "projects", "archived_projects", "drafts", "notifications", "settings"}
        for stage in self.root.glob(".archive-cleanup-*"):
            try:
                stage.resolve().relative_to(self.root.resolve())
                journal = stage / "transaction.json"
                transaction = json.loads(journal.read_text(encoding="utf-8"))
                if transaction.get("state") not in ("prepared", "committed"):
                    continue
                ids = transaction["ids"]
                if not isinstance(ids, list) or any(not isinstance(i, str) or len(i) != 32 or any(c not in "0123456789abcdef" for c in i) for i in ids):
                    continue
                values = transaction["next"] if transaction["state"] == "committed" else transaction["previous"]
                if set(values) != keys:
                    continue
                # Validate every path before the first mutation.
                paths = [(self.root / "conversations" / (i + ".json"), stage / (i + ".json")) for i in ids]
                for source, staged in paths:
                    source.resolve().relative_to(self.root.resolve())
                    staged.resolve().relative_to(stage.resolve())
                if transaction["state"] == "prepared":
                    for source, staged in paths:
                        if staged.exists():
                            if source.exists():
                                raise ValueError("清理恢复时发现同名记录，请保留数据并人工检查")
                            staged.rename(source)
                for key, value in values.items():
                    self.write(key, value)
                if transaction["state"] == "committed":
                    for source, staged in paths:
                        source.unlink(missing_ok=True)
                        staged.unlink(missing_ok=True)
                journal.unlink()
                (stage / "transaction.tmp").unlink(missing_ok=True)
                stage.rmdir()
            except (OSError, ValueError, KeyError, TypeError):
                logging.exception("Archive cleanup recovery needs attention: %s", stage)

    def read(self, name: str, default):
        with self.lock:
            try:
                return json.loads((self.root / (name + ".json")).read_text(encoding="utf-8"))
            except FileNotFoundError:
                return default
            except (json.JSONDecodeError, UnicodeError):
                logging.warning("Invalid desktop data file: %s", name)
                return default

    def write(self, name: str, value):
        with self.lock:
            self.root.mkdir(parents=True, exist_ok=True)
            target = self.root / (name + ".json")
            target.parent.mkdir(parents=True, exist_ok=True)
            temp = target.with_suffix(".tmp")
            temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
            temp.replace(target)

    def settings(self):
        return {**DEFAULTS, **self.read("settings", {})}

    def memories(self, workspace: str):
        return [m for m in self.read("memories", []) if m["scope"] == "global" or m["workspace"] == workspace]

    def save_memory(self, text: str, scope: str, workspace: str, ident: str = ""):
        text = str(text).strip()
        if not text or len(text) > 6000:
            raise ValueError("记忆内容应为 1–6000 字")
        if scope not in ("global", "project") or (scope == "project" and not workspace):
            raise ValueError("项目记忆需要先选择工作目录")
        with self.lock:
            rows = self.read("memories", [])
            if ident and not any(m["id"] == ident for m in self.memories(workspace)):
                raise ValueError("记忆不存在")
            if not ident and len(rows) >= 200:
                raise ValueError("记忆已达 200 条，请先整理")
            item = {"id": ident or uuid.uuid4().hex, "text": text, "scope": scope,
                    "workspace": workspace if scope == "project" else "", "updated": int(time.time())}
            rows = [m for m in rows if m["id"] != item["id"]] + [item]
            self.write("memories", rows)
            return item

    def delete_memory(self, ident: str, workspace: str):
        with self.lock:
            if not any(m["id"] == ident for m in self.memories(workspace)):
                raise ValueError("记忆不存在")
            self.write("memories", [m for m in self.read("memories", []) if m["id"] != ident])

    def task(self, text: str, conversation_id: str = "", workspace: str = ""):
        with self.lock:
            rows = self.read("tasks", [])
            item = {"id": uuid.uuid4().hex, "text": text[:2000], "status": "running",
                    "updated": int(time.time()), "result": "", "steps": [],
                    "conversation_id": conversation_id, "workspace": workspace, "archived": False}
            self.write("tasks", rows + [item])
            return item["id"]

    def update_task(self, ident: str, **changes):
        with self.lock:
            rows = self.read("tasks", [])
            for row in rows:
                if row["id"] == ident:
                    row.update(changes, updated=int(time.time()))
            self.write("tasks", rows)

    def conversation(self, ident: str):
        if len(ident) != 32 or any(c not in "0123456789abcdef" for c in ident):
            raise ValueError("对话标识无效")
        record = self.read("conversations/" + ident, None)
        if record is None:
            raise ValueError("对话不存在")
        return record

    def save_conversation(self, record: dict):
        ident = record["id"]
        if len(ident) != 32 or any(c not in "0123456789abcdef" for c in ident):
            raise ValueError("对话标识无效")
        with self.lock:
            self.write("conversations/" + ident, record)
            index = self.read("conversations", [])
            summary = {k: record.get(k) for k in (
                "id", "title", "workspace", "created", "updated", "status", "archived", "pinned", "backend", "remote_id")}
            self.write("conversations", [r for r in index if r["id"] != ident] + [summary])

    def conversation_list(self, archived: bool = False):
        return sorted([r for r in self.read("conversations", []) if bool(r.get("archived")) == archived],
                      key=lambda r: (bool(r.get("pinned")), r.get("updated", 0)), reverse=True)


def git_snapshot(workspace: str) -> dict:
    if not workspace:
        return {"ok": False, "msg": "请先选择 Git 项目目录"}

    def run(*args):
        # Fixed read-only arguments, no shell expansion or untrusted Git flags.
        p = subprocess.run(["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-c", "color.ui=false", *args],
                           cwd=workspace, capture_output=True, encoding="utf-8", errors="replace",
                           timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_PAGER": "cat"})
        if p.returncode:
            raise ValueError(p.stderr.strip()[:1200] or "Git 命令失败")
        return p.stdout[:100000]

    try:
        return {"ok": True, "root": run("rev-parse", "--show-toplevel").strip(),
                "status": run("status", "--short", "--branch"),
                "diff": run("diff", "--no-ext-diff", "--no-textconv", "--stat") + "\n" + run("diff", "--no-ext-diff", "--no-textconv") ,
                "staged": run("diff", "--cached", "--no-ext-diff", "--no-textconv"),
                "log": run("log", "-12", "--oneline", "--decorate") if run("rev-parse", "--verify", "--quiet", "HEAD").strip() else ""}
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        # A new repository has no HEAD yet, but still has a useful status/diff.
        try:
            status = run("status", "--short", "--branch")
            return {"ok": True, "root": workspace, "status": status, "diff": run("diff", "--no-ext-diff", "--no-textconv"),
                    "staged": run("diff", "--cached", "--no-ext-diff", "--no-textconv"), "log": "暂无提交"}
        except (ValueError, OSError, subprocess.TimeoutExpired):
            return {"ok": False, "msg": str(exc)}
