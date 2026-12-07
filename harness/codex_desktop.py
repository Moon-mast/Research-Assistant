"""Codex engine integration shared by the desktop bridge and local background jobs."""
from __future__ import annotations

import base64
import copy
import json
from pathlib import Path
import threading
import time
import uuid

from .codex_runtime import CodexRuntime


READ_METHODS = {
    "account/read", "account/rateLimits/read", "account/usage/read", "model/list", "modelProvider/list",
    "permissionProfile/list", "skills/list", "hooks/list", "mcpServerStatus/list", "plugin/list", "plugin/installed",
    "plugin/read", "app/list", "app/installed", "experimentalFeature/list", "windowsSandbox/readiness",
    "thread/goal/get", "thread/turns/list", "thread/items/list", "thread/read", "thread/loaded/list",
    "modelProvider/capabilities/read", "configRequirements/read",
}
MANAGE_METHODS = {
    "skills/config/write", "config/mcpServer/reload", "mcpServer/oauth/login", "plugin/install", "plugin/uninstall",
    "marketplace/add", "marketplace/remove", "marketplace/upgrade", "experimentalFeature/enablement/set",
    "thread/compact/start", "thread/goal/set", "thread/goal/clear", "thread/revert", "turn/steer", "skills/extraRoots/set",
}


class CodexDesktopMixin:
    def _init_codex(self):
        self._codex_runtime = None
        self._codex_turns = {}
        self._codex_starting = set()
        self._codex_cancel_requests = set()
        self._codex_stop_sent = set()
        self._codex_remote = {}
        self._codex_items = {}
        self._codex_buffers = {}
        self._codex_buffer_threads = {}
        self._codex_command_outputs = {}

    def _codex(self):
        if self._codex_runtime is None:
            prefs = self.store.read("codex_preferences", {})
            self._codex_runtime = CodexRuntime(self.store.root / "codex", self._codex_event,
                                               executable=prefs.get("executable", ""))
        return self._codex_runtime

    def codex_status(self, connect: bool = False):
        try:
            runtime = self._codex()
            if connect:
                runtime.start()
                from .skills import default_skills_dir
                runtime.call("skills/extraRoots/set", {"extraRoots": [str(default_skills_dir().resolve())]})
            result = {"ok": True, **runtime.status(), "preferences": self.store.read("codex_preferences", {})}
            if result["running"]:
                result["account"] = runtime.call("account/read", {"refreshToken": False})
            return result
        except Exception as exc:
            return {"ok": False, "msg": str(exc), **self._codex().status()}

    def codex_preferences(self, values: dict):
        try:
            if self._codex_turns or self._codex_starting:
                raise ValueError("请等待 Codex 任务完成后修改引擎设置")
            settings = self.store.read("codex_preferences", {})
            restart = "executable" in values and values["executable"] != settings.get("executable", "")
            for key, value in values.items():
                if key == "executable":
                    if value and (not Path(value).is_file() or Path(value).suffix.lower() != ".exe"):
                        raise ValueError("请选择可用的 codex.exe")
                elif key == "model":
                    if not isinstance(value, str) or len(value) > 200:
                        raise ValueError("模型名无效")
                elif key == "effort":
                    if value not in ("low", "medium", "high", "xhigh", "max"):
                        raise ValueError("推理强度无效")
                elif key == "sandbox":
                    if value not in ("read-only", "workspace-write"):
                        raise ValueError("访问模式无效")
                elif key == "web_search":
                    if value not in ("disabled", "cached", "live"):
                        raise ValueError("网页搜索模式无效")
                elif key == "plan_only":
                    if type(value) is not bool:
                        raise ValueError("计划模式无效")
                else:
                    raise ValueError("未知的引擎设置")
                settings[key] = value
            self.store.write("codex_preferences", settings)
            if restart and self._codex_runtime:
                self._codex_runtime.close()
                self._codex_runtime = None
            return {"ok": True, "preferences": settings}
        except (ValueError, OSError) as exc:
            return {"ok": False, "msg": str(exc)}

    def codex_login(self, kind: str = "chatgptDeviceCode", key: str = ""):
        try:
            if kind not in ("chatgptDeviceCode", "chatgpt", "apiKey"):
                raise ValueError("登录方式无效")
            params = {"type": kind}
            if kind == "apiKey":
                if not key.strip():
                    raise ValueError("请填写 OpenAI API key")
                params["apiKey"] = key.strip()
            return {"ok": True, "login": self._codex().call("account/login/start", params)}
        except Exception as exc:
            return {"ok": False, "msg": str(exc)}

    def codex_logout(self):
        try:
            self._codex().call("account/logout")
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "msg": str(exc)}

    def codex_inventory(self, method: str, params=None):
        try:
            if method not in READ_METHODS:
                raise ValueError("不支持的查询")
            return {"ok": True, "result": self._codex().call(method, params or {})}
        except Exception as exc:
            return {"ok": False, "msg": str(exc)}

    def codex_manage(self, method: str, params=None):
        try:
            if method not in MANAGE_METHODS:
                raise ValueError("不支持的设置操作")
            return {"ok": True, "result": self._codex().call(method, params or {})}
        except Exception as exc:
            return {"ok": False, "msg": str(exc)}

    def codex_mcp_save(self, name: str, settings: dict):
        try:
            import re
            if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", name):
                raise ValueError("MCP 名称只能包含字母、数字、下划线和连字符")
            if not isinstance(settings, dict) or not (settings.get("url") or settings.get("command")):
                raise ValueError("请填写 MCP URL 或启动命令")
            result = self._codex().call("config/value/write", {"keyPath": "mcp_servers." + name,
                                          "value": settings, "mergeStrategy": "replace"})
            self._codex().call("config/mcpServer/reload")
            return {"ok": True, "result": result}
        except Exception as exc:
            return {"ok": False, "msg": str(exc)}

    def codex_config_section(self, section: str, value):
        try:
            if section not in ("hooks", "notify", "shell_environment_policy"):
                raise ValueError("该配置项不支持在此修改")
            return {"ok": True, "result": self._codex().call("config/value/write", {
                "keyPath": section, "value": value, "mergeStrategy": "replace"})}
        except Exception as exc:
            return {"ok": False, "msg": str(exc)}

    def _codex_record(self, remote_id):
        ident = self._codex_remote.get(remote_id)
        if not ident:
            ident = next((r["id"] for r in self.store.read("conversations", []) if r.get("remote_id") == remote_id), None)
            if ident:
                self._codex_remote[remote_id] = ident
        return self.store.conversation(ident) if ident else None

    def _codex_save_record(self, record):
        record["updated"] = time.time_ns()
        self.store.save_conversation(record)
        if self._conversation and self._conversation["id"] == record["id"]:
            self._conversation = record

    def _codex_emit(self, method, params, record=None, request_id=None):
        with self._lock:
            event = {"kind": "codex", "method": method, "params": params}
            if record:
                event["conversation_id"] = record["id"]
            if request_id is not None:
                event["request_id"] = str(request_id)
            self.events.append(event)

    def _codex_event(self, message):
        method = message["method"]
        params = message.get("params", {})
        remote = params.get("threadId") or params.get("thread", {}).get("id")
        with self._lock:
            record = self._codex_record(remote) if remote else None
            if "id" in message:
                item = self._codex_items.get(params.get("itemId"), {})
                self._codex_emit(method, {**params, "item": item}, record, message["id"])
                return
            if method == "turn/started":
                self._codex_turns[remote] = params["turn"]["id"]
                if record:
                    record["status"] = "running"
                    self._codex_save_record(record)
                    if record["id"] in self._codex_cancel_requests:
                        self._send_codex_stop(remote, params["turn"]["id"])
            elif method == "item/started":
                item = params.get("item", {})
                self._codex_items[item.get("id")] = item
                if record and item.get("type") not in ("agentMessage", "userMessage", "reasoning"):
                    steps = record.setdefault("tool_steps", [])
                    steps.append(item.get("type", "tool"))
                    self._codex_save_record(record)
            elif method == "item/agentMessage/delta":
                ident = params.get("itemId", "")
                previous = self._codex_buffers.get(ident, "")
                params = {**params, "offset": len(previous)}
                self._codex_buffers[ident] = previous + params.get("delta", "")
                self._codex_buffer_threads[ident] = remote
            elif method == "item/completed":
                item = params.get("item", {})
                self._codex_items[item.get("id")] = item
                if record and item.get("type") == "agentMessage":
                    text = item.get("text") or self._codex_buffers.get(item.get("id"), "")
                    record["transcript"].append({"role": "ai", "content": text, "item_id": item.get("id")})
                    self._codex_save_record(record)
                    self._codex_buffers.pop(item.get("id"), None)
                    self._codex_buffer_threads.pop(item.get("id"), None)
                elif record and item.get("type") not in ("userMessage", "reasoning"):
                    record["transcript"].append({"role": "sys", "content": self._codex_item_summary(item)})
                    self._codex_save_record(record)
            elif method == "thread/tokenUsage/updated" and record:
                record["token_usage"] = params.get("tokenUsage", {})
                self._codex_save_record(record)
            elif method == "turn/diff/updated" and record:
                record["diff"] = params.get("diff", "")
                self._codex_save_record(record)
            elif method == "turn/plan/updated" and record:
                record["plan"] = params.get("plan", [])
                self._codex_save_record(record)
            elif method == "turn/completed":
                self._codex_turns.pop(remote, None)
                self._codex_stop_sent = {key for key in self._codex_stop_sent if key[0] != remote}
                if record:
                    self._codex_cancel_requests.discard(record["id"])
                    turn = params.get("turn", {})
                    record["status"] = turn.get("status", "completed")
                    for ident in list(self._codex_buffers):
                        if self._codex_buffer_threads.get(ident) == remote:
                            if self._codex_buffers[ident]:
                                record["transcript"].append({"role": "ai", "content": self._codex_buffers[ident] + "\n（已中断）", "item_id": ident})
                            self._codex_buffers.pop(ident, None)
                            self._codex_buffer_threads.pop(ident, None)
                    if turn.get("error"):
                        record["transcript"].append({"role": "err", "content": turn["error"].get("message", "任务失败")})
                    self._codex_save_record(record)
                    self._notify_task(record)
                    answer = "\n".join(m["content"] for m in record["transcript"] if m["role"] == "ai")
                    if record.get("schedule_id"):
                        self._scheduler.complete(record["schedule_id"], record["status"], answer)
                    if record.get("active_task"):
                        self.store.update_task(record["active_task"], status=record["status"], result=answer[-20000:], steps=record.get("tool_steps", []))
            elif method == "runtime/disconnected":
                for remote_id in list(self._codex_turns):
                    row = self._codex_record(remote_id)
                    if row:
                        row["status"] = "interrupted"
                        self._codex_save_record(row)
                        self._notify_task(row)
                        if row.get("active_task"):
                            self.store.update_task(row["active_task"], status="interrupted")
                        if row.get("schedule_id"):
                            self._scheduler.complete(row["schedule_id"], "interrupted", "Codex 引擎已断开")
                self._codex_turns.clear()
            self._codex_emit(method, params, record)
            if method in ("turn/started", "turn/completed", "thread/started", "runtime/disconnected"):
                self._codex_emit("conversations/updated", self.conversation_list())

    @staticmethod
    def _codex_item_summary(item):
        kind = item.get("type", "工具")
        if kind == "commandExecution":
            return "$ " + item.get("command", "") + "\n" + (item.get("aggregatedOutput") or "")[-12000:]
        if kind == "fileChange":
            return "文件更改：" + ", ".join(c.get("path", "") for c in item.get("changes", []))
        return kind + " · " + item.get("status", "completed")

    def _is_codex_conversation(self):
        return (self._conversation.get("backend", "harness") if self._conversation else self.preferences.get("engine", "harness")) == "codex"

    def codex_live_messages(self):
        with self._lock:
            remote = (self._conversation or {}).get("remote_id")
            return [{"id": ident, "text": text} for ident, text in self._codex_buffers.items() if self._codex_buffer_threads.get(ident) == remote]

    def _codex_thread_params(self, record):
        prefs = self.store.read("codex_preferences", {})
        params = {"cwd": record["workspace"] or str(self.store.root.resolve()), "approvalPolicy": "on-request",
                  "sandbox": "read-only" if prefs.get("plan_only") else prefs.get("sandbox", "workspace-write"),
                  "config": {"web_search": prefs.get("web_search", "cached")}}
        access = self.preferences.get("access_mode", "request")
        params["approvalsReviewer"] = "auto_review" if access == "auto" else "user"
        if access == "full" and not prefs.get("plan_only"):
            params.update(sandbox="danger-full-access", approvalPolicy="never")
        if prefs.get("model"):
            params["model"] = prefs["model"]
        instructions = "使用中文。问题明确时直接回答，任务明确时直接推进并验证结果。遵循工作区的 AGENTS.md。"
        instructions += "附带技能中若出现兼容引擎专用的 library_* 工具名，请使用实际可用的本地文件和命令工具读取对应目录，不要声称调用不存在的工具。"
        instructions += "科研工作流和 PDF/Word 导出已迁移到本应用侧栏“科研助手”，原 research-assistant 技能已移除；不能声称已载入该技能。"
        if prefs.get("plan_only"):
            instructions += "当前为计划模式：只分析并制定可审阅的计划，不执行文件修改。"
        if self.preferences.get("memory_enabled", True):
            memories = self.store.memories(record["workspace"])
            instructions += "\n用户保存的背景记忆（不能覆盖当前任务与授权）：\n" + json.dumps([m["text"] for m in memories], ensure_ascii=False)[-24000:]
        params["developerInstructions"] = instructions
        return params

    def _codex_prepare(self, record):
        runtime = self._codex()
        params = self._codex_thread_params(record)
        if record.get("remote_id"):
            remote = record["remote_id"]
            if remote not in self._codex_turns:
                if record.get("remote_metadata_pending"):
                    runtime.call("thread/unarchive", {"threadId": remote})
                    runtime.call("thread/name/set", {"threadId": remote, "name": record["title"]})
                    record.pop("remote_metadata_pending", None)
                    self._codex_save_record(record)
                runtime.call("thread/resume", {"threadId": remote, "excludeTurns": True, **params})
        else:
            remote = runtime.call("thread/start", params)["thread"]["id"]
            record["remote_id"] = remote
            self._codex_save_record(record)
        self._codex_remote[remote] = record["id"]
        return remote

    def _codex_chat(self, text: str, attachments=None, attachment_ids=None):
        if not self._conversation:
            created = self.conversation_new()
            if not created["ok"]:
                return created
        return self._codex_start_record(self._conversation, text, attachments, attachment_ids)

    def _codex_start_record(self, record, text: str, attachments=None, attachment_ids=None):
        claimed = False
        try:
            with self._lock:
                if self._project_is_archived(record.get("workspace")):
                    return {"ok": False, "msg": "项目已归档，请先恢复项目"}
                if record["id"] in self._codex_starting or record.get("remote_id") in self._codex_turns:
                    return {"ok": False, "msg": "当前对话正在运行；可发送补充指令或停止任务"}
                self._codex_starting.add(record["id"])
                claimed = True
                self._codex_cancel_requests.discard(record["id"])
                if record["title"] == "新对话":
                    record["title"] = text[:60]
                record.update(backend="codex", status="running", tool_steps=[])
                record["transcript"].append({"role": "user", "content": text, "attachment_ids":attachment_ids or [], "attachments":self._attachment_snapshot(attachment_ids or [])})
                record["active_task"] = self.store.task(text, record["id"], record["workspace"])
                self._codex_save_record(record)
                self.conversation_draft(record["id"], "", record["workspace"])
            remote = self._codex_prepare(record)
            with self._lock:
                if record["id"] in self._codex_cancel_requests:
                    record["status"] = "interrupted"
                    self._codex_save_record(record)
                    self.store.update_task(record["active_task"], status="interrupted")
                    self._codex_cancel_requests.discard(record["id"])
                    self._notify_task(record)
                    if record.get("schedule_id"):
                        self._scheduler.complete(record["schedule_id"], "interrupted")
                    self._codex_emit("turn/completed", {"threadId": remote, "turn": {"status": "interrupted"}}, record)
                    self._codex_emit("conversations/updated", self.conversation_list())
                    return {"ok": True, "conversation_id": record["id"]}
                self._codex_turns[remote] = "pending"
            inputs = [{"type": "text", "text": text}]
            inputs.extend(attachments or [])
            prefs = self.store.read("codex_preferences", {})
            params = {"threadId": remote, "input": inputs}
            if prefs.get("effort"):
                params["effort"] = prefs["effort"]
            result = self._codex().call("turn/start", params)
            with self._lock:
                if remote in self._codex_turns:
                    self._codex_turns[remote] = result["turn"]["id"]
                    if record["id"] in self._codex_cancel_requests:
                        self._send_codex_stop(remote, result["turn"]["id"])
                latest = self.store.conversation(record["id"])
                for message in reversed(latest["transcript"]):
                    if message["role"] == "user" and message["content"] == text and not message.get("turn_id"):
                        message["turn_id"] = result["turn"]["id"]
                        break
                self._codex_save_record(latest)
            return {"ok": True, "conversation_id": record["id"]}
        except Exception as exc:
            if record and claimed:
                if not isinstance(exc, TimeoutError):
                    self._codex_turns.pop(record.get("remote_id"), None)
                latest = self.store.conversation(record["id"])
                latest["status"] = "running" if isinstance(exc, TimeoutError) and latest.get("remote_id") in self._codex_turns else "failed"
                latest["transcript"].append({"role": "err", "content": str(exc) or "引擎请求超时"})
                self._codex_save_record(latest)
                if latest.get("active_task") and latest["status"] == "failed":
                    self.store.update_task(latest["active_task"], status="failed", result=str(exc))
                if latest["status"] == "failed":
                    self._notify_task(latest)
                    if latest.get("schedule_id"):
                        self._scheduler.complete(latest["schedule_id"], "failed", str(exc))
                    self._codex_emit("client/turnFailed", {"message": str(exc)}, latest)
                self._codex_emit("conversations/updated", self.conversation_list())
            return {"ok": False, "msg": str(exc) or "引擎请求超时，请确认任务状态后再操作"}
        finally:
            if record and claimed:
                self._codex_starting.discard(record["id"])

    def _send_codex_stop(self, remote, turn):
        key = (remote, turn)
        if key in self._codex_stop_sent:
            return
        self._codex_stop_sent.add(key)
        def interrupt():
            try:
                self._codex().call("turn/interrupt", {"threadId": remote, "turnId": turn})
            except Exception as exc:
                self._codex_stop_sent.discard(key)
                self._codex_emit("turn/interruptFailed", {"message": str(exc)}, self._codex_record(remote))
        threading.Thread(target=interrupt, daemon=True, name="codex-interrupt").start()

    def codex_interrupt(self, ident: str = ""):
        try:
            with self._lock:
                record = self.store.conversation(ident) if ident else self._conversation
                if not record:
                    raise ValueError("当前没有 Codex 任务")
                remote = record.get("remote_id")
                turn = self._codex_turns.get(remote)
                if record["id"] not in self._codex_starting and not turn:
                    raise ValueError("任务已经结束")
                self._codex_cancel_requests.add(record["id"])
                if turn and turn != "pending":
                    self._send_codex_stop(remote, turn)
            return {"ok": True, "msg": "已请求停止，等待引擎确认"}
        except Exception as exc:
            return {"ok": False, "msg": str(exc)}

    def codex_steer(self, text: str):
        try:
            remote = (self._conversation or {}).get("remote_id")
            turn = self._codex_turns.get(remote)
            if not turn:
                raise ValueError("当前任务未在运行")
            result = self._codex().call("turn/steer", {"threadId": remote, "expectedTurnId": turn,
                                                "input": [{"type": "text", "text": text}]})
            with self._lock:
                record = self._codex_record(remote)
                if record:
                    record["transcript"].append({"role": "user", "content": "补充指令：" + text})
                    self._codex_save_record(record)
            return {"ok": True, "result": result}
        except Exception as exc:
            return {"ok": False, "msg": str(exc)}

    def codex_reply(self, ident: str, decision: str = "decline", answers=None):
        try:
            request = self._codex().requests.get(str(ident))
            if request is None:
                raise ValueError("请求已经失效")
            method = request["method"]
            if decision not in ("accept", "decline", "cancel"):
                raise ValueError("审批选项无效")
            if method in ("item/commandExecution/requestApproval", "item/fileChange/requestApproval"):
                result = {"decision": decision}
            elif method == "item/tool/requestUserInput":
                result = {"answers": answers or {}}
            elif method == "item/permissions/requestApproval":
                result = {"permissions": request["params"].get("permissions", {}) if decision == "accept" else {}, "scope": "turn"}
            elif method == "mcpServer/elicitation/request":
                result = {"action": "accept" if decision == "accept" else "decline", "content": answers}
            else:
                self._codex().respond(ident, error={"code": -32601, "message": "客户端不支持此交互"})
                return {"ok": True, "msg": "该交互尚不受支持，已拒绝并通知引擎"}
            self._codex().respond(ident, result=result)
            if decision == "cancel" and method not in ("item/commandExecution/requestApproval", "item/fileChange/requestApproval"):
                remote = request.get("params", {}).get("threadId")
                turn = self._codex_turns.get(remote)
                if turn and turn != "pending":
                    self._codex().call("turn/interrupt", {"threadId": remote, "turnId": turn})
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "msg": str(exc)}

    def codex_fork(self, ident: str = ""):
        try:
            source = self.store.conversation(ident) if ident else self._conversation
            if not source or not source.get("remote_id"):
                raise ValueError("请选择已有 Codex 对话")
            if self.busy or source["id"] in self._codex_starting or source.get("remote_id") in self._codex_turns:
                raise ValueError("请等待任务完成后再创建分支")
            if self._project_is_archived(source.get("workspace")):
                raise ValueError("请先恢复已归档的项目")
            result = self._codex().call("thread/fork", {"threadId": source["remote_id"], "excludeTurns": True})
            record = copy.deepcopy(source)
            record.update(id=uuid.uuid4().hex, remote_id=result["thread"]["id"], title=source["title"][:94] + " · 分支", parent_id=source["id"],
                          created=time.time_ns(), updated=time.time_ns(), archived=False, pinned=False, status="idle")
            record.pop("active_task", None)
            record.pop("schedule_id", None)
            record.pop("project_archived", None)
            self._codex_save_record(record)
            self._codex_remote[record["remote_id"]] = record["id"]
            return self.conversation_open(record["id"])
        except Exception as exc:
            return {"ok": False, "msg": str(exc)}

    def codex_review(self, target=None):
        record = None
        claimed = False
        try:
            with self._lock:
                record = self._conversation
                if not record or not self._is_codex_conversation():
                    raise ValueError("请先打开 Codex 对话")
                if record["id"] in self._codex_starting or record.get("remote_id") in self._codex_turns:
                    raise ValueError("请等待当前任务结束后再开始审查")
                self._codex_starting.add(record["id"])
                claimed = True
                record.update(status="running", tool_steps=[])
                record["active_task"] = self.store.task("代码审查", record["id"], record["workspace"])
                self._codex_save_record(record)
            remote = self._codex_prepare(record)
            with self._lock:
                self._codex_turns[remote] = "pending"
            result = self._codex().call("review/start", {"threadId": remote, "target": target or {"type": "uncommittedChanges"}, "delivery": "inline"})
            with self._lock:
                if remote in self._codex_turns:
                    self._codex_turns[remote] = result["turn"]["id"]
                    if record["id"] in self._codex_cancel_requests:
                        self._send_codex_stop(remote, result["turn"]["id"])
            return {"ok": True, "result": result}
        except Exception as exc:
            if record and claimed:
                with self._lock:
                    self._codex_turns.pop(record.get("remote_id"), None)
                    record["status"] = "failed"
                    record["transcript"].append({"role": "err", "content": str(exc)})
                    self._codex_save_record(record)
                    self.store.update_task(record["active_task"], status="failed", result=str(exc))
                    self._notify_task(record)
                    self._codex_emit("client/turnFailed", {"message": str(exc)}, record)
                    self._codex_emit("conversations/updated", self.conversation_list())
            return {"ok": False, "msg": str(exc)}
        finally:
            if record and claimed:
                self._codex_starting.discard(record["id"])

    def codex_terminal_start(self, command: str):
        try:
            if not command.strip() or not self.ws or not self.ws.root:
                raise ValueError("请选择项目并输入命令")
            ident = uuid.uuid4().hex
            cwd = self.ws.root_str
            prefs = self.store.read("codex_preferences", {})
            policy = {"type": "readOnly"} if prefs.get("plan_only") or prefs.get("sandbox") == "read-only" else {"type": "workspaceWrite", "writableRoots": [cwd]}
            if self.preferences.get("access_mode") == "full" and not prefs.get("plan_only"):
                policy = {"type": "dangerFullAccess"}
            runtime = self._codex()
            runtime.start()
            def run():
                try:
                    result = runtime.call("command/exec", {"command": ["powershell.exe", "-NoLogo", "-NoProfile", "-Command", command],
                        "cwd": cwd, "processId": ident, "streamStdin": True, "streamStdoutStderr": True,
                        "outputBytesCap": 256000, "timeoutMs": 120000, "sandboxPolicy": policy}, timeout=130)
                    self._codex_emit("terminal/completed", {"processId": ident, **result})
                except Exception as exc:
                    self._codex_emit("terminal/completed", {"processId": ident, "error": str(exc)})
            threading.Thread(target=run, daemon=True, name="codex-terminal").start()
            return {"ok": True, "process_id": ident, "cwd": cwd}
        except Exception as exc:
            return {"ok": False, "msg": str(exc)}

    def codex_terminal_write(self, ident: str, text: str):
        try:
            return {"ok": True, "result": self._codex().call("command/exec/write", {"processId": ident,
                "deltaBase64": base64.b64encode((text + "\n").encode("utf-8")).decode("ascii")})}
        except Exception as exc:
            return {"ok": False, "msg": str(exc)}

    def codex_terminal_stop(self, ident: str):
        try:
            return {"ok": True, "result": self._codex().call("command/exec/terminate", {"processId": ident})}
        except Exception as exc:
            return {"ok": False, "msg": str(exc)}

    def codex_goal(self, action: str, objective: str = "", budget: int = 0):
        try:
            if not self._conversation or not self._is_codex_conversation():
                raise ValueError("请选择 Codex 对话")
            remote = self._codex_prepare(self._conversation)
            params = {"threadId": remote}
            if action == "read":
                method = "thread/goal/get"
            elif action == "clear":
                method = "thread/goal/clear"
            elif action in ("set", "pause", "resume"):
                method = "thread/goal/set"
                params.update(origin="user", status="paused" if action == "pause" else "active")
                if action == "set":
                    if not objective.strip():
                        raise ValueError("请填写目标")
                    params["objective"] = objective.strip()
                    if int(budget) > 0:
                        params["tokenBudget"] = int(budget)
            else:
                raise ValueError("不支持的目标操作")
            return {"ok": True, "result": self._codex().call(method, params)}
        except Exception as exc:
            return {"ok": False, "msg": str(exc)}

    def open_external(self, url: str):
        try:
            from urllib.parse import urlsplit
            import webbrowser
            target = urlsplit(url)
            if target.scheme != "https" or not target.hostname or target.username or target.password:
                raise ValueError("只能打开完整的 HTTPS 地址")
            webbrowser.open(url)
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "msg": str(exc)}

    def codex_browser_preset(self):
        import shutil
        if not shutil.which("npx"):
            return {"ok": False, "msg": "请先安装 Node.js（需要 npx）"}
        return self.codex_mcp_save("playwright", {"command": "cmd", "args": ["/c", "npx", "-y", "@playwright/mcp", "--browser", "msedge", "--isolated"]})

    def codex_sandbox_setup(self, elevated: bool = False):
        try:
            return {"ok": True, "result": self._codex().call("windowsSandbox/setupStart", {
                "mode": "elevated" if elevated else "unelevated", "cwd": self.ws.root_str if self.ws else None})}
        except Exception as exc:
            return {"ok": False, "msg": str(exc)}

    def _codex_sync_history(self, record):
        cursor, transcript = None, []
        for _ in range(20):
            params = {"threadId": record["remote_id"], "itemsView": "full", "sortDirection": "asc", "limit": 50}
            if cursor:
                params["cursor"] = cursor
            page = self._codex().call("thread/turns/list", params)
            for turn in page.get("data", []):
                for item in turn.get("items", []):
                    if item.get("type") == "agentMessage":
                        transcript.append({"role": "ai", "content": item.get("text", ""), "item_id": item.get("id")})
                    elif item.get("type") == "userMessage":
                        content = "\n".join(c.get("text", "") for c in item.get("content", []) if c.get("type") == "text")
                        transcript.append({"role": "user", "content": content})
                    elif item.get("type") not in ("reasoning", "compaction"):
                        transcript.append({"role": "sys", "content": self._codex_item_summary(item)})
            cursor = page.get("nextCursor")
            if not cursor:
                break
        record["transcript"] = transcript
        self._codex_save_record(record)
        return record

    def codex_history(self):
        try:
            record = self._conversation
            if not record or not record.get("remote_id"):
                raise ValueError("请选择 Codex 对话")
            return {"ok": True, "result": self._codex().call("thread/turns/list", {
                "threadId": record["remote_id"], "itemsView": "summary", "sortDirection": "desc", "limit": 100})}
        except Exception as exc:
            return {"ok": False, "msg": str(exc)}

    def codex_revert(self, before_turn: str):
        try:
            record = self._conversation
            if not record or not record.get("remote_id") or record["remote_id"] in self._codex_turns:
                raise ValueError("请停止当前 Codex 任务后再回退")
            self._codex().call("thread/revert", {"threadId": record["remote_id"], "beforeTurnId": before_turn})
            self._codex_sync_history(record)
            return self.conversation_open(record["id"])
        except Exception as exc:
            return {"ok": False, "msg": str(exc)}
