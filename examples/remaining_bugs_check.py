"""其余问题的离线回归：python -B examples/remaining_bugs_check.py。"""
from __future__ import annotations

from dataclasses import fields
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["HARNESS_ENV_FILE"] = str(Path(tempfile.gettempdir()) / "harness-test-no-env")

from assistant_web import Bridge
from harness.desktop import DesktopStore
from harness.config import HarnessConfig
from harness.pdf_tools import build_pdf_tools
from harness.skills import Skill, _build_library_tools
from harness.tools import _format_result
from harness.workspace import FolderWorkspace, build_folder_tools


class RemainingBugsCheck(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = patch("assistant_web.DesktopStore", return_value=DesktopStore(Path(tmp.name)))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_collaboration_preloads_skill_only_into_main(self):
        bridge = Bridge()
        bridge._ensure_engine(HarnessConfig(api_key="test", collab_enabled=True))
        critic_before = list(bridge.engine.critic._extra_system)
        result = bridge.preload_skill("galaxy-ui")
        self.assertTrue(result.startswith("已载入："), result)
        self.assertIn("【已预载技能】", bridge.engine.main._extra_system[-1])
        self.assertEqual(bridge.engine.critic._extra_system, critic_before)
        bridge.clear()
        self.assertIn("【已预载技能】", bridge.engine.main._extra_system[-1])

    def test_save_config_keeps_advanced_settings(self):
        bridge = Bridge()
        original = HarnessConfig(api_key="test", temperature=0.2, max_iterations=123,
                                 request_timeout=17, tool_timeout=8, verbose=True,
                                 system_prompt="custom prompt", context_budget_tokens=7000,
                                 context_compress=False, context_keep_recent=3,
                                 llm_thinking="disabled", llm_max_tokens=777,
                                 llm_retry_max=1)
        bridge.config = original
        with patch("harness.providers.apply_credentials"), patch("harness.providers.set_collab"):
            result = bridge.save_config(base_url=original.base_url, model="new-model",
                                        collab=True, critic="critic", persist=True)
        self.assertTrue(result["ok"])
        changed = {"model", "collab_enabled", "collab_critic_model"}
        for field in fields(original):
            if field.name not in changed:
                self.assertEqual(getattr(bridge.config, field.name), getattr(original, field.name), field.name)

    def test_read_file_returns_full_allowed_chunk(self):
        with tempfile.TemporaryDirectory() as tmp:
            text = "正文abc\n" * 1500
            Path(tmp, "long.txt").write_bytes(text.encode("utf-8"))
            tool = build_folder_tools(FolderWorkspace(tmp))[1]
            result = tool.invoke('{"path":"long.txt"}')
            self.assertTrue(result.ok)
            self.assertTrue(result.content == text, "允许范围内的正文被截断")

    def test_read_file_resumes_without_gaps(self):
        with tempfile.TemporaryDirectory() as tmp:
            text = "汉字\r\nabc😀\n" * 4000
            Path(tmp, "long.txt").write_bytes(text.encode("utf-8"))
            tool = build_folder_tools(FolderWorkspace(tmp))[1]
            offset, chunks = 0, []
            for _ in range(20):
                result = tool.invoke(json.dumps({"path": "long.txt", "offset": offset,
                                                 "max_chars": 100000}))
                self.assertTrue(result.ok, result.content)
                self.assertLessEqual(len(result.content), 13000)
                body, _, _ = result.content.partition("\n…[")
                chunks.append(body)
                match = re.search(r"offset=(\d+)", result.content)
                if not match:
                    break
                self.assertGreater(int(match[1]), offset)
                offset = int(match[1])
            self.assertTrue("".join(chunks) == text, "文本续读存在缺失或重复")

    def _read_pdf_pages(self, pages):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "test.pdf").touch()
            reader = SimpleNamespace(is_encrypted=False,
                                     pages=[SimpleNamespace(extract_text=lambda t=t: t) for t in pages])
            fake_pdf = SimpleNamespace(PdfReader=lambda _: reader)
            tool = build_pdf_tools(FolderWorkspace(tmp))[1]
            args = {"path": "test.pdf"}
            output = []
            with patch("harness.pdf_tools._require_pypdf", return_value=fake_pdf):
                for _ in range(30):
                    result = tool.invoke(json.dumps(args))
                    self.assertTrue(result.ok, result.content)
                    self.assertLessEqual(len(result.content), 13000)
                    body = result.content.partition("\n…[")[0]
                    output.append(re.sub(r"———— P\d+ ————\n", "", body).replace("\n", ""))
                    cursor = re.search(r"first_page=(\d+), last_page=(\d+), page_offset=(\d+)", result.content)
                    if not cursor:
                        break
                    args.update(first_page=int(cursor[1]), last_page=int(cursor[2]), page_offset=int(cursor[3]))
                else:
                    self.fail("分页没有结束")
            self.assertTrue("".join(output) == "".join(pages), "PDF 续读存在缺失或重复")

    def test_pdf_long_single_page_resumes_without_gaps(self):
        self._read_pdf_pages(["A" * 31000])

    def test_pdf_multiple_pages_resumes_without_gaps(self):
        self._read_pdf_pages(["A" * 8000, "B" * 9000, "C" * 7000])

    def test_pdf_exact_page_boundary(self):
        self._read_pdf_pages(["A" * (12000 - len("———— P1 ————\n")), "B"])

    def test_library_read_keeps_long_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            text = "abc汉字" * 1800
            (root / "sample.txt").write_bytes(text.encode("utf-8"))
            skill = Skill(name="test", description="test", path=root / "SKILL.md",
                          dir=root, body="", library=root)
            tool = _build_library_tools(skill)[1]
            result = tool.invoke('{"path":"sample.txt"}')
            self.assertTrue(result.ok)
            self.assertTrue(result.content == text)

    def test_real_pdf_extraction_and_resume(self):
        from pypdf import PdfWriter
        from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject

        with tempfile.TemporaryDirectory() as tmp:
            writer = PdfWriter()
            page = writer.add_blank_page(612, 792)
            font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                                     NameObject("/Subtype"): NameObject("/Type1"),
                                     NameObject("/BaseFont"): NameObject("/Helvetica")})
            page[NameObject("/Resources")] = DictionaryObject({
                NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})})
            text = "abcdefghijklmnop" * 1000
            content = DecodedStreamObject()
            content.set_data(f"BT /F1 10 Tf 10 700 Td ({text}) Tj ET".encode("ascii"))
            page[NameObject("/Contents")] = writer._add_object(content)
            writer.write(Path(tmp) / "real.pdf")
            tool = build_pdf_tools(FolderWorkspace(tmp))[1]
            first = tool.invoke('{"path":"real.pdf"}')
            self.assertTrue(first.ok, first.content)
            match = re.search(r"page_offset=(\d+)", first.content)
            self.assertIsNotNone(match)
            second = tool.invoke(json.dumps({"path": "real.pdf", "page_offset": int(match[1])}))
            self.assertTrue(second.ok, second.content)
            head = "———— P1 ————\n"
            body = first.content.partition("\n…[")[0].removeprefix(head) + second.content.removeprefix(head)
            self.assertTrue(body == text, "真实 PDF 分页后正文必须完整")

    def test_default_tool_output_limit_stays_small(self):
        self.assertIn("已截断", _format_result("A" * 5000))


if __name__ == "__main__":
    unittest.main(verbosity=2)
