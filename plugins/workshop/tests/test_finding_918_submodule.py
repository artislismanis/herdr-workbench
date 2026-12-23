import isolation  # noqa: F401
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.features import plan_check  # noqa: E402


class Submodule(unittest.TestCase):
    def test_a_moved_submodule_keeps_the_rest_of_the_change(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)

            def git(*args):
                subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=work, check=True, capture_output=True)

            git("init", "-q")
            (work / "mod").mkdir()
            for n, commit in ((1, "1" * 40), (2, "2" * 40)):
                (work / "a.py").write_text(f"def f():\n    return {n}\n", encoding="utf-8")
                git("add", "a.py")
                git("update-index", "--add", "--cacheinfo", f"160000,{commit},mod")
                git("commit", "-qm", "x")
                if n == 1:
                    git("update-ref", "refs/remotes/origin/main", "HEAD")
            self.assertEqual(plan_check.changed(work, "main"), ["a.py#f", "mod"])
