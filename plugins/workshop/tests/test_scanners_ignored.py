import isolation  # noqa: F401
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workshop import scanners
from workshop.tools import Tools


class CommittedButIgnored(unittest.TestCase):
    def test_a_committed_file_is_scanned_even_where_git_ignores_it(self):
        work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, work)

        def git(*args):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=work, check=True, capture_output=True)

        git("init", "-q")
        (work / "kept").write_text("x\n")
        git("add", "kept")
        git("commit", "-qm", "base")
        (work / ".gitignore").write_text("local_*\n")
        (work / "local_run.py").write_text("x = 1\n")
        git("add", ".gitignore")
        git("add", "-f", "local_run.py")
        git("commit", "-qm", "change")
        with mock.patch.object(scanners, "scan", lambda work, names: "\n".join(names)):
            self.assertIn("local_run.py", Tools.scan(Tools.__new__(Tools), work, "HEAD~1").splitlines())


if __name__ == "__main__":
    unittest.main()
