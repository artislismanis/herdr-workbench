import isolation  # noqa: F401
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import pack  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.tools import Tools  # noqa: E402


class KilledStatus(unittest.TestCase):
    """A git status stopped at its time limit leaves no index lock, as one blocks each later commit."""

    def test_a_status_past_its_limit_leaves_no_lock(self):
        work = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q"], cwd=work, check=True, capture_output=True)
        (work / "sub").mkdir()
        (work / "sub" / "x").write_text("x\n", encoding="utf-8")
        os.mkfifo(work / "sub" / ".gitignore")  # git blocks on it as it lists new files, with the index locked
        with mock.patch.object(pack, "SECONDS", 1), self.assertRaisesRegex(ToolError, "ran past"):
            Tools().changes(work)
        self.assertFalse((work / ".git" / "index.lock").exists())


if __name__ == "__main__":
    unittest.main()
