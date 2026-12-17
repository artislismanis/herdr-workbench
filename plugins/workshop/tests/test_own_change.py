import isolation  # noqa: F401
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workshop.tools import Tools  # noqa: E402


class OwnChange(unittest.TestCase):
    """What a branch adds to its base stays the same when it is rebased or takes the base in, and differs when its work does."""

    def setUp(self):
        self.work = Path(tempfile.mkdtemp())
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "t")
        self.git("config", "user.email", "t@example.test")
        self.commit("base.txt", "base")
        self.git("checkout", "-q", "-b", "layer")
        self.old = self.commit("layer.txt", "layer")
        self.git("checkout", "-q", "main")
        self.commit("main.txt", "main moved on")
        self.git("update-ref", "refs/remotes/origin/main", "main")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.work, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, name, text):
        (self.work / name).write_text(text)
        self.git("add", name)
        self.git("commit", "-q", "-m", text)
        return self.git("rev-parse", "HEAD")

    def own(self, commit):
        return Tools().own_change(self.work, commit, "main")

    def test_a_rebase_onto_the_new_base_is_the_same_change(self):
        self.git("checkout", "-q", "layer")
        self.git("rebase", "-q", "main")
        self.assertEqual(self.own(self.git("rev-parse", "HEAD")), self.own(self.old))

    def test_taking_the_base_in_is_the_same_change(self):
        self.git("checkout", "-q", "layer")
        self.git("merge", "-q", "--no-edit", "main")
        self.assertEqual(self.own(self.git("rev-parse", "HEAD")), self.own(self.old))

    def test_more_work_is_another_change(self):
        self.git("checkout", "-q", "layer")
        self.assertNotEqual(self.own(self.commit("more.txt", "more")), self.own(self.old))


if __name__ == "__main__":
    unittest.main()
