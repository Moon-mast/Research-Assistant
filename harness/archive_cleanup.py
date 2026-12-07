"""Confirmed cleanup of local archive records; project paths are metadata only."""
import time
import uuid
import json


class ArchiveCleanupMixin:
    def _archive_cleanup_snapshot(self):
        projects = self.store.read("archived_projects", [])
        chats = sorted(row["id"] for row in self.store.read("conversations", []) if row.get("archived"))
        tasks = sorted(row["id"] for row in self.store.read("tasks", [])
                       if row.get("archived") or row.get("conversation_id") in chats)
        return {"projects": sorted(projects), "conversations": chats, "tasks": tasks}

    def archive_cleanup_preview(self):
        with self._lock, self.store.lock:
            snapshot = self._archive_cleanup_snapshot()
            token = uuid.uuid4().hex
            self._archive_cleanup_plan = {"token": token, "expires": time.monotonic() + 300, "snapshot": snapshot}
            return {"ok": True, "token": token, "counts": {key: len(value) for key, value in snapshot.items()},
                    "note": "永久删除本地已归档项目条目、对话及关联任务记录，同时移除相关草稿与通知。不会删除项目文件、共享附件或 Codex 引擎中的历史。"}

    def archive_cleanup(self, token: str):
        with self._lock, self.store.lock:
            stage, moved, previous = None, [], {}
            try:
                plan = getattr(self, "_archive_cleanup_plan", None)
                if not plan or plan["token"] != token or plan["expires"] < time.monotonic():
                    raise ValueError("清理确认已失效，请重新查看清理范围")
                snapshot = self._archive_cleanup_snapshot()
                if snapshot != plan["snapshot"]:
                    raise ValueError("归档内容已变化，请重新查看并确认清理范围")
                ids = set(snapshot["conversations"])
                if self.busy or self._codex_turns or self._codex_starting:
                    raise ValueError("请等待所有任务结束后再清理归档")
                if self._conversation and self._conversation["id"] in ids:
                    raise ValueError("请先切换到未归档的对话")
                # Only validated conversation IDs become filesystem paths.
                paths = []
                for ident in ids:
                    self.store.conversation(ident)
                    path = self.store.root / "conversations" / (ident + ".json")
                    path.resolve().relative_to(self.store.root.resolve())
                    paths.append(path)
                keys = ("conversations", "tasks", "projects", "archived_projects", "drafts", "notifications", "settings")
                defaults = {"drafts": {}, "settings": {}}
                previous = {key: self.store.read(key, defaults.get(key, [])) for key in keys}
                archived_keys = {self._project_key(p) for p in snapshot["projects"]}
                values = {
                    "conversations": [r for r in previous["conversations"] if r["id"] not in ids],
                    "tasks": [r for r in previous["tasks"] if r["id"] not in snapshot["tasks"]],
                    "projects": [p for p in previous["projects"] if self._project_key(p) not in archived_keys],
                    "archived_projects": [],
                    "drafts": {k: v for k, v in previous["drafts"].items() if k not in ids and not (k.startswith("@") and self._project_key(k[1:]) in archived_keys)},
                    "notifications": [r for r in previous["notifications"] if r.get("conversation_id") not in ids],
                    "settings": dict(previous["settings"]),
                }
                if values["settings"].get("active_conversation") in ids:
                    values["settings"]["active_conversation"] = ""
                stage = self.store.root / (".archive-cleanup-" + uuid.uuid4().hex)
                stage.mkdir(parents=True)
                journal = stage / "transaction.json"
                transaction = {"state": "prepared", "ids": sorted(ids), "previous": previous, "next": values}
                journal.write_text(json.dumps(transaction, ensure_ascii=False), encoding="utf-8")
                for path in paths:
                    staged = stage / path.name
                    path.rename(staged)
                    moved.append((path, staged))
                for key, value in values.items():
                    self.store.write(key, value)
                transaction["state"] = "committed"
                temporary = stage / "transaction.tmp"
                temporary.write_text(json.dumps(transaction, ensure_ascii=False), encoding="utf-8")
                temporary.replace(journal)
            except (ValueError, OSError) as exc:
                for path, staged in moved:
                    if staged.exists():
                        staged.rename(path)
                for key, value in previous.items():
                    self.store.write(key, value)
                if stage and stage.exists():
                    (stage / "transaction.json").unlink(missing_ok=True)
                    (stage / "transaction.tmp").unlink(missing_ok=True)
                    stage.rmdir()
                return {"ok": False, "msg": str(exc)}
            self._archive_cleanup_plan = None
            warning = ""
            try:
                for _, staged in moved:
                    staged.unlink()
                journal.unlink()
                stage.rmdir()
            except OSError as exc:
                warning = "列表已清理，部分本地文件将在重启时继续清理：" + str(exc)
            self._notifications_unread_count = sum(not r.get("read") for r in values["notifications"])
            self.preferences.update(values["settings"])
            self._codex_remote = {remote: ident for remote, ident in self._codex_remote.items() if ident not in ids}
            return {"ok": True, "warning": warning, "counts": {key: len(value) for key, value in snapshot.items()}, "conversations": self.conversation_list()}
