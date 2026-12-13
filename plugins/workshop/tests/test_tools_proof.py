import isolation  # noqa: F401
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.tools import Tools  # noqa: E402

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.test"]
BUGGY = "def add(a, b):\n    return a - b\n"
FIXED = "def add(a, b):\n    return a + b\n"  # the same size, as a stale bytecode cache would miss it
TEST = "import unittest\nfrom add import add\n\n\nclass Adds(unittest.TestCase):\n    def test_adds(self):\n        self.assertEqual(add(2, 3), 5)\n"


class RedToGreen(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work, self.out = Path(tmp.name) / "wt", Path(tmp.name)
        self.work.mkdir()
        self.tools = Tools()
        self.git("init", "-q")
        self.write("add.py", BUGGY)
        self.write("gone.txt", "removed by the change\n")
        self.write("kept.log", "tracked, though ignored\n")
        self.write(".gitignore", "*.log\n.env\n")
        self.git("add", "-A")
        self.git("add", "-f", "kept.log")
        self.git("commit", "-qm", "base")
        self.base = self.git("rev-parse", "HEAD").strip()
        # The change: committed in part, the rest left uncommitted, as nothing is committed for the builder until open-pr.
        self.write("add.py", FIXED)
        self.git("rm", "-q", "gone.txt")
        self.git("commit", "-qam", "fix")
        self.write("tests_new/test_add.py", TEST)
        self.write("tests_new/__init__.py", "")
        self.write("kept.log", "changed by the change\n")
        self.write(".env", "SECRET=1\n")

    def git(self, *args):
        return subprocess.run([*GIT, *args], cwd=self.work, capture_output=True, text=True, check=True).stdout

    def write(self, name, text):
        (self.work / name).parent.mkdir(exist_ok=True)
        (self.work / name).write_text(text)

    def read(self, name):
        return (self.work / name).read_text() if (self.work / name).exists() else None

    def run_test(self):
        finished, output = self.out / "exit", self.out / "log"
        finished.unlink(missing_ok=True)
        env = {"TEST": "tests_new.test_add", "PYTHONDONTWRITEBYTECODE": "1"}
        self.tools.start_command(f'{sys.executable} -m unittest "$TEST"', self.work, output, finished, env=env)
        until = time.time() + 30
        while not (finished.exists() and finished.read_text().strip()) and time.time() < until:
            time.sleep(0.05)
        return finished.read_text().strip(), output.read_text()

    def state(self):
        return self.git("ls-files", "-s"), self.git("status", "--porcelain"), self.git("rev-parse", "HEAD")

    def test_the_test_fails_at_the_base_and_passes_with_the_change_which_comes_back_whole(self):
        before = self.state()
        head = self.tools.proof_snapshot(self.work)
        base, missing = self.tools.base_tree(self.work, self.base, head, ["tests_new/test_add.py", "tests_new/__init__.py"])
        self.assertEqual(missing, [])
        self.tools.lay_tree(self.work, head, base)
        self.assertEqual((self.read("add.py"), self.read("gone.txt"), self.read("kept.log")), (BUGGY, "removed by the change\n", "tracked, though ignored\n"))
        self.assertEqual((self.read("tests_new/test_add.py"), self.read(".env")), (TEST, "SECRET=1\n"))
        code, output = self.run_test()
        self.assertEqual(code, "1", output)
        self.assertIn("AssertionError: -1 != 5", output)
        self.tools.lay_tree(self.work, base, head)
        self.assertEqual(self.tools.proof_snapshot(self.work), head)
        self.assertEqual((self.read("add.py"), self.read("gone.txt"), self.read("kept.log"), self.read(".env")), (FIXED, None, "changed by the change\n", "SECRET=1\n"))
        code, output = self.run_test()
        self.assertEqual(code, "0", output)
        self.assertEqual(self.state(), before)

    def test_files_new_to_the_change_go_at_the_base_and_their_folder_with_them(self):
        head = self.tools.proof_snapshot(self.work)
        base, _ = self.tools.base_tree(self.work, self.base, head, [])
        self.tools.lay_tree(self.work, head, base)
        self.assertFalse((self.work / "tests_new").exists())
        self.tools.lay_tree(self.work, base, head)
        self.assertEqual(self.read("tests_new/test_add.py"), TEST)

    def test_a_listed_file_the_change_doesnt_have_is_missing(self):
        head = self.tools.proof_snapshot(self.work)
        _, missing = self.tools.base_tree(self.work, self.base, head, ["no/such.py", "../outside.py", "/etc/hosts", ".env"])
        self.assertEqual(missing, ["no/such.py", "../outside.py", "/etc/hosts", ".env"])

    def test_a_command_is_running_until_its_gone(self):
        done = subprocess.Popen(["true"])
        done.wait()
        self.assertEqual((self.tools.running(os.getpid()), self.tools.running(done.pid)), (True, False))

    def test_the_changes_to_files_that_set_checks_are_found(self):
        self.write("pyproject.toml", "[tool]\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "config")
        self.git("update-ref", "refs/remotes/origin/main", self.base)
        self.assertEqual(self.tools.check_changes(self.work, "main"), ["pyproject.toml"])


if __name__ == "__main__":
    unittest.main()
