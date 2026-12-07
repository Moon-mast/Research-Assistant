"""Persistent local schedules. Jobs run only while a desktop scheduler is alive."""
from __future__ import annotations

import threading
import time
import uuid


class LocalScheduler:
    def __init__(self, store, launch, clock=time.time):
        self.store, self.launch, self.clock = store, launch, clock
        self.stop_event = threading.Event()
        self.thread = None

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.thread = threading.Thread(target=self._run, daemon=True, name="local-scheduler")
        self.thread.start()

    def _run(self):
        while not self.stop_event.wait(8):
            self.tick()

    def tick(self):
        due = []
        now = self.clock()
        with self.store.lock:
            rows = self.store.read("schedules", [])
            for row in rows:
                if row.get("enabled") and row.get("next_run", 0) <= now and row.get("last_status") != "running":
                    row.update(last_status="running", last_run=now)
                    interval = row.get("interval_minutes", 0)
                    row["next_run"] = now + interval * 60 if interval else 0
                    if not interval:
                        row["enabled"] = False
                    due.append(dict(row))
            if due:
                self.store.write("schedules", rows)
        for row in due:
            try:
                result = self.launch(row)
                if not result.get("ok"):
                    self.complete(row["id"], "failed", result.get("msg", "任务启动失败"))
            except Exception as exc:
                self.complete(row["id"], "failed", str(exc))

    def complete(self, ident, status, result=""):
        with self.store.lock:
            rows = self.store.read("schedules", [])
            for row in rows:
                if row["id"] == ident:
                    row.update(last_status=status, last_result=str(result)[-4000:])
            self.store.write("schedules", rows)

    def close(self):
        self.stop_event.set()
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(timeout=2)


class ScheduledTasksMixin:
    def _init_scheduler(self):
        self._scheduler = LocalScheduler(self.store, self._launch_scheduled_task)
        self._notifications_unread_count = sum(not n.get("read") for n in self.store.read("notifications", []))
        rows = self.store.read("schedules", [])
        if any(r.get("last_status") == "running" for r in rows):
            for row in rows:
                if row.get("last_status") == "running":
                    row["last_status"] = "interrupted"
            self.store.write("schedules", rows)

    def schedules_list(self):
        return {"ok": True, "items": self.store.read("schedules", []), "running_while_app_open": True}

    def schedule_save(self, values: dict):
        try:
            from pathlib import Path
            title, prompt = str(values.get("title", "")).strip(), str(values.get("prompt", "")).strip()
            raw_workspace = values.get("workspace") or (self.ws.root_str if self.ws else "")
            if not raw_workspace:
                raise ValueError("请选择项目目录")
            workspace = str(Path(raw_workspace).resolve())
            interval = int(values.get("interval_minutes", 0))
            due = float(values.get("next_run", time.time()))
            if not title or not prompt or len(prompt) > 20000 or not Path(workspace).is_dir():
                raise ValueError("请填写任务名称、任务内容和有效的项目目录")
            if interval < 0 or interval > 525600 or (interval and interval < 1):
                raise ValueError("重复间隔应为 1–525600 分钟；0 表示仅一次")
            with self.store.lock:
                rows = self.store.read("schedules", [])
                ident = values.get("id") or uuid.uuid4().hex
                previous = next((r for r in rows if r["id"] == ident), {})
                if previous.get("last_status") == "running":
                    raise ValueError("请等待当前定时任务完成后再编辑")
                item = {**previous, "id": ident, "title": title, "prompt": prompt, "workspace": workspace,
                        "interval_minutes": interval, "next_run": due, "enabled": bool(values.get("enabled", True)),
                        "last_status": previous.get("last_status", "idle")}
                self.store.write("schedules", [r for r in rows if r["id"] != ident] + [item])
            self._scheduler.start()
            return self.schedules_list()
        except (ValueError, OSError, TypeError) as exc:
            return {"ok": False, "msg": str(exc)}

    def schedule_toggle(self, ident: str, enabled: bool):
        with self.store.lock:
            rows = self.store.read("schedules", [])
            row = next((r for r in rows if r["id"] == ident), None)
            if not row:
                return {"ok": False, "msg": "任务不存在"}
            row["enabled"] = bool(enabled)
            if enabled and not row.get("next_run"):
                row["next_run"] = time.time()
            self.store.write("schedules", rows)
        self._scheduler.start()
        return self.schedules_list()

    def schedule_run(self, ident: str):
        with self.store.lock:
            row = next((r for r in self.store.read("schedules", []) if r["id"] == ident), None)
            if not row:
                return {"ok": False, "msg": "任务不存在"}
            if row.get("last_status") == "running":
                return {"ok": False, "msg": "任务正在运行"}
            self._scheduler.complete(ident, "running")
        try:
            result = self._launch_scheduled_task(row)
        except Exception as exc:
            result = {"ok": False, "msg": str(exc)}
        if not result.get("ok"):
            self._scheduler.complete(ident, "failed", result.get("msg", ""))
        return result

    def _launch_scheduled_task(self, job):
        if self._project_is_archived(job["workspace"]):
            return {"ok": False, "msg": "项目已归档，请恢复后再运行自动任务"}
        record = {"id": uuid.uuid4().hex, "title": job["title"], "workspace": job["workspace"], "backend": "codex",
                  "created": time.time_ns(), "updated": time.time_ns(), "archived": False, "pinned": False,
                  "status": "idle", "transcript": [], "engine_state": {}, "schedule_id": job["id"]}
        self.store.save_conversation(record)
        return self._codex_start_record(record, job["prompt"])

    def notifications_list(self):
        return {"ok": True, "items": list(reversed(self.store.read("notifications", [])))}

    def notifications_read(self):
        with self.store.lock:
            rows = self.store.read("notifications", [])
            for row in rows:
                row["read"] = True
            self.store.write("notifications", rows)
            self._notifications_unread_count = 0
        return self.notifications_list()

    def _notify_task(self, record):
        with self.store.lock:
            rows = self.store.read("notifications", [])
            rows.append({"id": uuid.uuid4().hex, "conversation_id": record["id"], "title": record["title"],
                         "status": record["status"], "created": time.time(), "read": False})
            self.store.write("notifications", rows[-200:])
            self._notifications_unread_count = sum(not n.get("read") for n in rows[-200:])
