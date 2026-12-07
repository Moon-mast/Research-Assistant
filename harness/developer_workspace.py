"""Workspace files, attachments and explicit Git actions for the desktop UI."""
from __future__ import annotations

import hashlib
import json
import mimetypes
import os
from pathlib import Path
import subprocess
import uuid


class DeveloperWorkspaceMixin:
    def workspace_tree(self, path: str = "."):
        try:
            if not self.ws or not self.ws.root:
                raise ValueError("请先选择项目目录")
            root = self.ws._resolve(path)
            if not root.is_dir():
                raise ValueError("不是目录")
            rows = []
            for child in sorted(root.iterdir(), key=lambda p: (not p.is_dir(), p.name.casefold())):
                if child.name in (".git", "node_modules", ".venv", "__pycache__"):
                    continue
                try:
                    child.resolve().relative_to(self.ws.root)
                except ValueError:
                    continue
                rows.append({"name": child.name, "path": str(child.relative_to(self.ws.root)), "dir": child.is_dir()})
                if len(rows) >= 1000:
                    break
            return {"ok": True, "path": str(root.relative_to(self.ws.root)), "entries": rows}
        except (ValueError, OSError) as exc:
            return {"ok": False, "msg": str(exc)}

    def workspace_read(self, path: str):
        try:
            target = self.ws._resolve(path)
            if target.stat().st_size > 512000:
                raise ValueError("文件超过编辑器的 500 KB 上限，请使用文件工具分页读取")
            raw = target.read_bytes()
            if b"\0" in raw:
                raise ValueError("此文件为二进制文件")
            text = raw.decode("utf-8-sig")
            return {"ok": True, "path": path, "text": text, "sha256": hashlib.sha256(raw).hexdigest()}
        except (ValueError, OSError, UnicodeError, AttributeError) as exc:
            return {"ok": False, "msg": str(exc)}

    def workspace_save(self, path: str, text: str, expected_sha256: str = ""):
        try:
            target = self.ws._resolve(path)
            if len(text.encode("utf-8")) > 512000:
                raise ValueError("文件超过编辑器上限")
            raw = target.read_bytes() if target.exists() else b""
            current = hashlib.sha256(raw).hexdigest() if target.exists() else ""
            if current != expected_sha256:
                raise ValueError("文件已被其他操作修改，请重新加载后合并内容")
            target.parent.mkdir(parents=True, exist_ok=True)
            if b"\r\n" in raw:
                text = text.replace("\r\n", "\n").replace("\n", "\r\n")
            output = text.encode("utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8")
            with target.open("wb") as stream:
                stream.write(output)
            return self.workspace_read(path)
        except (ValueError, OSError, AttributeError) as exc:
            return {"ok": False, "msg": str(exc)}

    def project_instructions(self, content=None):
        if content is None:
            result = self.workspace_read("AGENTS.md")
            if not result["ok"] and self.ws and self.ws.root and not (self.ws.root / "AGENTS.md").exists():
                return {"ok": True, "text": "", "sha256": ""}
            return result
        return {"ok": False, "msg": "请通过文件编辑器保存 AGENTS.md，以检查文件是否被同时修改"}

    def workspace_asset(self, path: str):
        try:
            import base64
            target = self.ws._resolve(path)
            mime = mimetypes.guess_type(target.name)[0]
            if mime not in ("application/pdf", "image/png", "image/jpeg", "image/webp", "image/gif") or target.stat().st_size > 20 * 1024 * 1024:
                raise ValueError("仅支持不超过 20 MB 的 PDF 或图片预览")
            return {"ok": True, "path": path, "mime": mime, "url": "data:" + mime + ";base64," + base64.b64encode(target.read_bytes()).decode("ascii")}
        except (ValueError, OSError, AttributeError) as exc:
            return {"ok": False, "msg": str(exc)}

    def workspace_open_asset(self, path: str):
        result = self.workspace_asset(path)
        if result["ok"]:
            os.startfile(str(self.ws._resolve(path)))
        return {"ok": result["ok"], "msg": result.get("msg", "已在系统应用中打开")}

    def _git_exec(self, args, cwd=None):
        if not self.ws or not self.ws.root:
            raise ValueError("请先选择 Git 项目")
        result = subprocess.run(["git", "-c", "core.fsmonitor=false", "-c", "color.ui=false", *args],
                                cwd=cwd or self.ws.root, text=True, encoding="utf-8", errors="replace",
                                capture_output=True, timeout=45, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode:
            raise ValueError(result.stderr.strip()[:3000] or result.stdout[:3000] or "Git 操作失败")
        return result.stdout[:100000]

    def git_action(self, action: str, paths=None, value: str = ""):
        try:
            if self.busy:
                raise ValueError("请等待当前兼容模型任务完成后再修改 Git 状态")
            if action in ("stage", "unstage"):
                if not isinstance(paths, list) or not paths:
                    raise ValueError("请选择文件")
                safe = []
                for path in paths:
                    resolved = self.ws._resolve(path)
                    rel = resolved.relative_to(self.ws.root)
                    if ".git" in rel.parts:
                        raise ValueError("不能操作 Git 内部文件")
                    safe.append(str(rel))
                args = ["add", "--", *safe] if action == "stage" else ["restore", "--staged", "--", *safe]
            elif action == "commit":
                if not value.strip():
                    raise ValueError("请填写提交说明")
                args = ["commit", "-m", value.strip()]
            elif action in ("branch", "checkout"):
                self._git_exec(["check-ref-format", "--branch", value])
                args = ["switch", "-c", value] if action == "branch" else ["switch", value]
            elif action == "branches":
                return {"ok": True, "text": self._git_exec(["branch", "--format=%(refname:short)"])}
            elif action in ("fetch", "pull", "push"):
                args = {"fetch": ["fetch"], "pull": ["pull", "--ff-only"], "push": ["push"]}[action]
            elif action == "worktrees":
                return {"ok": True, "text": self._git_exec(["worktree", "list", "--porcelain"])}
            elif action == "worktree_create":
                self._git_exec(["check-ref-format", "--branch", value])
                target = (self.store.root / "worktrees" / uuid.uuid4().hex).resolve()
                target.relative_to(self.store.root.resolve())
                target.parent.mkdir(parents=True, exist_ok=True)
                text = self._git_exec(["worktree", "add", "-b", value, str(target)])
                return {"ok": True, "text": text, "path": str(target)}
            elif action == "diff_file":
                target = self.ws._resolve(value)
                args = ["diff", "--no-ext-diff", "--no-textconv", "--", str(target.relative_to(self.ws.root))]
            else:
                raise ValueError("不支持的 Git 操作")
            text = self._git_exec(args)
            return {"ok": True, "text": text, "snapshot": self.git_status()}
        except (ValueError, OSError, subprocess.TimeoutExpired, AttributeError) as exc:
            return {"ok": False, "msg": str(exc)}

    def attachment_import(self, paths: list[str]):
        try:
            if not isinstance(paths, list) or len(paths) > 12:
                raise ValueError("一次最多添加 12 个附件")
            rows = self.store.read("attachments", [])
            added = []
            for raw in paths:
                source = Path(raw).expanduser().resolve()
                if not source.is_file() or source.stat().st_size > 20 * 1024 * 1024:
                    raise ValueError("附件不存在或超过 20 MB：" + source.name)
                mime = mimetypes.guess_type(source.name)[0] or "text/plain"
                if not (mime.startswith("image/") or mime.startswith("text/") or source.suffix.lower() in (".pdf", ".py", ".js", ".ts", ".json", ".csv", ".md", ".toml", ".yaml", ".yml", ".log", ".txt")):
                    raise ValueError("暂不支持的附件类型：" + source.name)
                ident = uuid.uuid4().hex
                target = self.store.root / "attachments" / (ident + source.suffix.lower())
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(source.read_bytes())
                if source.suffix.lower() == ".pdf":
                    from pypdf import PdfReader
                    parts, remaining = [], 2000000
                    for page in PdfReader(str(target)).pages:
                        part = (page.extract_text() or "")[:remaining]
                        parts.append(part)
                        remaining -= len(part) + 2
                        if remaining <= 0:
                            break
                    content = "\n\n".join(parts)
                elif mime.startswith("image/"):
                    content = ""
                else:
                    content = target.read_text(encoding="utf-8-sig")[:2000000]
                if content:
                    target.with_suffix(target.suffix + ".txt").write_text(content, encoding="utf-8")
                item = {"id": ident, "name": source.name, "path": str(target.resolve()), "mime": mime, "chars": len(content)}
                rows.append(item)
                added.append({k: v for k, v in item.items() if k != "path"})
            self.store.write("attachments", rows)
            return {"ok": True, "items": added}
        except (ValueError, OSError, UnicodeError) as exc:
            return {"ok": False, "msg": str(exc)}

    def choose_attachments(self):
        try:
            import webview
            paths = webview.windows[0].create_file_dialog(webview.OPEN_DIALOG, allow_multiple=True)
            return self.attachment_import(list(paths or []))
        except Exception as exc:
            return {"ok": False, "msg": str(exc)}

    def attachment_read(self, ident: str, offset: int = 0, max_chars: int = 12000):
        rows = self.store.read("attachments", [])
        row = next((r for r in rows if r["id"] == ident), None)
        if not row or row["mime"].startswith("image/"):
            raise ValueError("文本附件不存在")
        path = Path(row["path"])
        content = path.with_suffix(path.suffix + ".txt").read_text(encoding="utf-8")
        offset = max(0, int(offset))
        text = content[offset:offset + min(max(1, max_chars), 12000)]
        return {"name": row["name"], "text": text, "next_offset": offset + len(text), "total_chars": len(content)}

    def _prepare_attachments(self, ids, for_codex=False):
        import base64
        rows = self.store.read("attachments", [])
        text, images, codex = [], [], []
        if len(ids) > 12:
            raise ValueError("附件过多")
        for ident in ids:
            row = next((r for r in rows if r["id"] == ident), None)
            if not row:
                raise ValueError("附件已失效，请重新添加")
            if row["mime"].startswith("image/"):
                if not for_codex:
                    encoded = base64.b64encode(Path(row["path"]).read_bytes()).decode("ascii")
                    images.append("data:" + row["mime"] + ";base64," + encoded)
                codex.append({"type": "localImage", "path": row["path"]})
            else:
                excerpt = self.attachment_read(ident, max_chars=12000)
                text.append("附件 " + row["name"] + "（id=" + ident + "；总字符 " + str(row["chars"]) + "，可用 read_attachment 续读）：\n" + excerpt["text"])
                path = Path(row["path"])
                codex.append({"type": "text", "text": "附件 " + row["name"] + " 的提取文本位于：" + str(path.with_suffix(path.suffix + ".txt")) + "。请按需读取。"})
        return "\n\n".join(text), images, codex
