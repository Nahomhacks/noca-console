import time
import unittest
from pathlib import Path

from noca_console import backend
from noca_console.backend import Backend, TTLCache, noca_json, run
from noca_console.config import Config

from . import FAKE_NOCA


def calls():
    p = Path(FAKE_NOCA + ".calls")
    return p.read_text().splitlines() if p.exists() else []


class CacheTest(unittest.TestCase):
    def test_expiry(self):
        c = TTLCache(ttl=0.05)
        c.put("a", 1)
        self.assertEqual(c.get("a"), 1)
        time.sleep(0.08)
        self.assertIsNone(c.get("a"))

    def test_size_bound_drops_least_recent(self):
        c = TTLCache(ttl=None, size=2)
        c.put("a", 1); c.put("b", 2); c.get("a"); c.put("c", 3)
        self.assertEqual((c.get("a"), c.get("b"), c.get("c")), (1, None, 3))


class CommandTest(unittest.TestCase):
    def test_uses_the_configured_binary(self):
        self.assertEqual(backend.NOCA, FAKE_NOCA)

    def test_json_and_errors(self):
        self.assertEqual(noca_json("gateway", "status"), {"data": {"status": "running"}})
        self.assertEqual(noca_json("fail"), {"error": "it broke"})

    def test_missing_program(self):
        self.assertEqual(run(["/nonexistent/noca"]), (False, "", "/nonexistent/noca not found"))

    def test_timeout(self):
        ok, _, err = run(["/bin/sleep", "2"], timeout=0.2)
        self.assertFalse(ok)
        self.assertIn("timed out", err)


class BackendTest(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.b = Backend(Config(Path(tempfile.mkdtemp()) / "config.json"))

    def test_finished_tasks_are_read_once(self):
        before = len(calls())
        first = self.b.task("t-1")
        self.assertEqual(first["status"]["data"]["status"], "completed")
        self.b._snap.clear()
        self.assertIs(self.b.task("t-1"), first)
        self.assertEqual(len(calls()) - before, 2)  # one status + one events read, then cached

    def test_arguments_are_passed_as_a_list(self):
        self.b.stop("t-1")
        self.assertTrue(any(c.endswith("task stop my-agent --task-id t-1") for c in calls()))

    def test_task_list_is_cached(self):
        before = len(calls())
        self.b.tasks(); self.b.tasks()
        self.assertEqual(len(calls()) - before, 1)


class RestartTest(unittest.TestCase):
    def test_marker_written_by_a_shell_still_counts(self):
        import subprocess
        import tempfile
        from noca_console.__main__ import is_restart
        marker = Path(tempfile.mkdtemp()) / ".opened-boot"
        boot = subprocess.run(["sysctl", "-n", "kern.boottime"], capture_output=True, text=True).stdout
        marker.write_text(boot)  # with the trailing newline, as `sysctl ... > file` leaves it
        self.assertTrue(is_restart(marker))


if __name__ == "__main__":
    unittest.main()
