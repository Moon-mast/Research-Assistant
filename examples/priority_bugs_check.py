"""前三项问题的离线回归：无需真实密钥，不访问外部服务。

运行：python -B examples/priority_bugs_check.py
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from http.server import ThreadingHTTPServer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
# 不读取开发者的真实 .env；测试始终使用下面的假配置。
os.environ["HARNESS_ENV_FILE"] = str(Path(tempfile.gettempdir()) / "harness-test-no-env")

from assistant_web import Bridge
from harness.desktop import DesktopStore, protect_key
from harness.config import HarnessConfig
from harness.tools import make_tool
from harness import python_tools
from examples.mock_e2e import Handler, SEEN


class PriorityBugsCheck(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = DesktopStore(Path(tmp.name))
        patcher = patch("assistant_web.DesktopStore", return_value=store)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cfg = HarnessConfig(base_url="https://example.invalid/v1",
                                 api_key="test-key", model="test-model")

    def test_boot_restores_engine_and_keeps_history(self):
        with patch.object(HarnessConfig, "from_env", return_value=self.cfg):
            bridge = Bridge()
            self.assertTrue(bridge.boot()["has_engine"])
        engine = bridge.engine
        engine.messages.append({"role": "user", "content": "keep me"})
        bridge.boot()
        self.assertIs(bridge.engine, engine)
        self.assertEqual(engine.messages[-1]["content"], "keep me")

    def test_boot_without_credentials(self):
        with patch.object(HarnessConfig, "from_env", return_value=HarnessConfig()):
            bridge = Bridge()
            self.assertFalse(bridge.boot()["has_engine"])
            self.assertFalse(bridge.chat("hello")["ok"])

    def test_blank_key_keeps_existing_key_on_same_endpoint(self):
        bridge = Bridge()
        bridge.config = self.cfg
        result = bridge.save_config(base_url=self.cfg.base_url + "/",
                                    model="new-model", api_key="", persist=False)
        self.assertTrue(result["ok"])
        self.assertIsNotNone(bridge.engine)
        self.assertEqual(bridge.config.api_key, "test-key")
        self.assertNotIn("test-key", json.dumps(result))

    def test_switch_endpoint_does_not_reuse_key(self):
        bridge = Bridge()
        bridge.config = self.cfg
        result = bridge.save_config(base_url="https://other.invalid/v1",
                                    model="new-model", api_key="", persist=False)
        self.assertFalse(result["ok"])
        self.assertIs(bridge.config, self.cfg)

    def test_new_key_replaces_existing_key(self):
        bridge = Bridge()
        bridge.config = self.cfg
        result = bridge.save_config(base_url=self.cfg.base_url,
                                    model=self.cfg.model, api_key="replacement")
        self.assertTrue(result["ok"])
        self.assertEqual(bridge.config.api_key, "replacement")

    def test_collab_and_persist_keep_key(self):
        bridge = Bridge()
        bridge.config = self.cfg
        with patch("harness.providers.apply_credentials") as persist, \
                patch("harness.providers.set_collab"):
            result = bridge.save_config(base_url=self.cfg.base_url,
                                        model=self.cfg.model, api_key="",
                                        collab=True, critic="test-critic", persist=True)
        self.assertTrue(result["ok"])
        self.assertEqual(bridge.engine_kind, "collab")
        self.assertEqual(bridge.engine.main.config.api_key, "test-key")
        persisted = bridge.store.read("connection", {})
        self.assertNotIn("test-key", json.dumps(persisted))
        self.assertEqual(protect_key(persisted["encrypted_key"], decrypt=True), "test-key")
        persist.assert_not_called()  # GUI no longer writes plaintext keys to .env.

    def test_boot_local_without_key_then_chat(self):
        SEEN.clear()
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        cfg = HarnessConfig(base_url=f"http://127.0.0.1:{server.server_port}/v1",
                            api_key="", model="mock", request_timeout=3)
        try:
            with patch.object(HarnessConfig, "from_env", return_value=cfg):
                bridge = Bridge()
                self.assertTrue(bridge.boot()["has_engine"])
            # 第一次构建客户端时继承无效代理；回环服务仍应可以直连。
            with patch.dict(os.environ, {"HTTP_PROXY": "http://127.0.0.1:1",
                                         "HTTPS_PROXY": "http://127.0.0.1:1", "NO_PROXY": ""}):
                self.assertTrue(bridge.chat("6 * 7?")["ok"])
                deadline = time.monotonic() + 8
                while bridge.busy and time.monotonic() < deadline:
                    time.sleep(0.01)
            self.assertFalse(bridge.busy)
            events = bridge.pull()["events"]
            self.assertTrue(any(e["kind"] == "ai" and "42" in e["text"] for e in events), events)
            self.assertEqual(len(SEEN), 2)
        finally:
            server.shutdown()
            server.server_close()

    def test_python_infinite_loop_is_terminated(self):
        tool = python_tools.build_python_tools()[0]
        with patch.object(python_tools, "PYTHON_TIMEOUT", 1):
            start = time.monotonic()
            result = tool.invoke(json.dumps({"code": "while True: pass"}))
        self.assertFalse(result.ok)
        self.assertIn("已终止", result.content)
        self.assertLess(time.monotonic() - start, 4)

    def test_tool_timeout_returns_promptly_and_describes_thread_limit(self):
        release = threading.Event()

        def slow(value: str):
            release.wait(0.8)
            return value

        tool = make_tool(slow, timeout=0.05)
        start = time.monotonic()
        try:
            result = tool.invoke('{"value":"done"}')
            elapsed = time.monotonic() - start
            self.assertFalse(result.ok)
            self.assertLess(elapsed, 0.4)
            self.assertIn("仍可能", result.content)
        finally:
            release.set()

    def test_python_timeout_stops_late_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "late.txt"
            started = Path(tmp) / "started.txt"
            code = ("import time\nfrom pathlib import Path\n"
                    f"Path({str(started)!r}).write_text('started')\n"
                    "time.sleep(3)\n"
                    f"Path({str(marker)!r}).write_text('should not happen')\n")
            tool = python_tools.build_python_tools()[0]
            tool.timeout = 5
            with patch.object(python_tools, "PYTHON_TIMEOUT", 1.5, create=True):
                result = tool.invoke(json.dumps({"code": code}))
            self.assertFalse(result.ok)
            self.assertTrue(started.exists(), "脚本必须实际开始执行，才能验证超时终止")
            time.sleep(3)
            self.assertFalse(marker.exists(), "超时后脚本仍然写入了文件")

    def test_python_output_and_error(self):
        tool = python_tools.build_python_tools()[0]
        result = tool.invoke(json.dumps({"code": "print('hello')"}))
        self.assertTrue(result.ok)
        self.assertEqual(result.content, "hello")
        result = tool.invoke(json.dumps({"code": "raise ValueError('example')"}))
        self.assertIn("ValueError", result.content)


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    unittest.main(verbosity=2)
