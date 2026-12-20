import isolation  # noqa: F401
import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import updates  # noqa: E402
from workshop.doctor import up_to_date  # noqa: E402
from workshop.store import Store  # noqa: E402


class Updates(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.main, self.installed, self.store = root / "main", root / "installed", Store(root / "state")
        self.git(root, "init", "-q", "-b", "main", str(self.main))
        self.merge("First")
        self.git(root, "clone", "-q", str(self.main), str(self.installed))
        self.now = 1000.0

    def git(self, where, *argv):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *argv], cwd=where, check=True, capture_output=True)

    def merge(self, title):
        self.git(self.main, "commit", "-q", "--allow-empty", "-m", title)

    def install(self):
        self.git(self.installed, "fetch", "-q")
        self.git(self.installed, "checkout", "-q", "--detach", "origin/main")

    def look(self):
        with contextlib.redirect_stdout(io.StringIO()):
            updates.look(self.store, self.installed, lambda: self.now)
        return self.store.read(updates.STATE)["missing"]

    def test_it_lists_what_main_has_and_the_install_lacks(self):
        self.assertEqual(self.look(), [])
        self.merge("Second")
        self.merge("Third")
        self.now += updates.EVERY
        self.assertEqual(self.look(), ["Third", "Second"])

    def test_it_asks_github_once_a_day(self):
        with mock.patch("workshop.updates.missing", return_value=[]) as asked:
            self.look()
            self.now += updates.EVERY - 1
            self.look()
            self.assertEqual(asked.call_count, 1)
            self.now += 1
            self.look()
            self.assertEqual(asked.call_count, 2)

    def test_an_install_clears_it_without_waiting_a_day(self):
        self.merge("Second")
        self.assertEqual(self.look(), ["Second"])
        self.install()
        self.assertEqual(self.look(), [])

    def test_a_failed_look_keeps_the_last_answer_and_waits_a_day(self):
        self.merge("Second")
        self.look()
        self.main.rename(self.main.with_name("gone"))
        self.now += updates.EVERY
        self.assertEqual(self.look(), ["Second"])
        self.assertEqual(self.store.read(updates.STATE)["looked"], self.now)

    def test_doctor_warns_with_the_command_and_never_fails(self):
        self.assertEqual(up_to_date(self.installed).note, "")
        self.merge("Second")
        found = up_to_date(self.installed)
        self.assertTrue(found.ok)
        self.assertIn("warning: 1 behind main: Second", found.note)
        self.assertIn(f"{self.installed}/install.sh", found.note)
        self.main.rename(self.main.with_name("gone"))
        self.assertTrue(up_to_date(self.installed).skipped)


if __name__ == "__main__":
    unittest.main()
