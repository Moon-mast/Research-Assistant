"""Scheduler claims, restart recovery and early cancellation regressions."""
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from codex_check import CodexCheck


class ScheduledCheck(CodexCheck):
    # Keep the fixture lifecycle without running the inherited test suite twice.
    def test_scheduler_claims_once_and_prevents_overlap(self):
        calls = []
        self.b._scheduler.launch = lambda job: calls.append(job) or {"ok": True}
        self.b._scheduler.clock = lambda: 1000
        self.store.write("schedules", [{"id": "job", "enabled": True, "next_run": 900,
                                      "interval_minutes": 1, "last_status": "idle"}])
        self.b._scheduler.tick()
        self.b._scheduler.clock = lambda: 2000
        self.b._scheduler.tick()
        self.assertEqual(len(calls), 1)
        self.b._scheduler.complete("job", "completed", "done")
        self.b._scheduler.tick()
        self.assertEqual(len(calls), 2)

    def test_scheduled_result_notifies_without_switching_current_chat(self):
        active = self.b._conversation["id"]
        result = self.b.schedule_save({"title": "Scheduled", "prompt": "scheduled work",
                                     "workspace": str(self.project), "next_run": time.time() + 3600})
        ident = result["items"][0]["id"]
        self.assertTrue(self.b.schedule_run(ident)["ok"])
        self.wait(lambda: self.b.schedules_list()["items"][0]["last_status"] == "completed")
        self.assertEqual(self.b._conversation["id"], active)
        self.assertEqual(self.b.notifications_list()["items"][0]["title"], "Scheduled")

    def test_cancel_during_engine_start_finishes_task_and_notifies(self):
        entered, resume = threading.Event(), threading.Event()
        prepare = self.b._codex_prepare
        def delayed(record):
            entered.set()
            resume.wait(5)
            return prepare(record)
        self.b._codex_prepare = delayed
        worker = threading.Thread(target=lambda: self.b.chat("cancel before start"))
        worker.start()
        try:
            self.assertTrue(entered.wait(5))
            self.assertTrue(self.b.codex_interrupt()["ok"])
        finally:
            resume.set()
            worker.join(5)
        self.assertEqual(self.b._conversation["status"], "interrupted")
        self.assertEqual(self.b.notifications_list()["items"][0]["status"], "interrupted")
        self.assertFalse(self.b.pull()["busy"])

    def test_restart_recovers_claimed_schedule(self):
        self.store.write("schedules", [{"id": "job", "last_status": "running"}])
        self.b._init_scheduler()
        self.assertEqual(self.b.schedules_list()["items"][0]["last_status"], "interrupted")

    def test_archived_project_does_not_start_scheduled_task(self):
        archived = self.b.project_archive(str(self.project))
        self.assertTrue(archived['ok'], archived)
        result = self.b._launch_scheduled_task({'id': 'archived-job', 'workspace': str(self.project), 'title': 'No run', 'prompt': 'work'})
        self.assertFalse(result['ok'])
        self.assertFalse(self.b._codex_starting)
        self.assertFalse(self.b._codex_turns)

    def test_editor_preserves_windows_newlines_and_bom(self):
        file = self.project / "windows.txt"
        file.write_bytes(b"\xef\xbb\xbfhello\r\nworld\r\n")
        original = self.b.workspace_read("windows.txt")
        self.assertTrue(self.b.workspace_save("windows.txt", "new\ntext\n", original["sha256"])["ok"])
        self.assertEqual(file.read_bytes(), b"\xef\xbb\xbfnew\r\ntext\r\n")


if __name__ == "__main__":
    import unittest
    suite = unittest.TestSuite(ScheduledCheck(name) for name in ScheduledCheck.__dict__ if name.startswith("test_"))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(not result.wasSuccessful())
