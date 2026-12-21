import isolation  # noqa: F401
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.tools import Tools  # noqa: E402

LEAD = "lead-token-for-tests"


class ThenKeepsTheToken(unittest.TestCase):
    def test_the_then_command_keeps_the_token_the_repo_command_loses(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {"GH_TOKEN": LEAD, "GITHUB_TOKEN": LEAD}):
            work = Path(folder)
            then = f'echo "${{GH_TOKEN:-none}}" > {work / "then.txt"}'
            Tools().start_command(f'echo "${{GH_TOKEN:-none}}" > {work / "cmd.txt"}', work, work / "out", work / "fin", then=then)
            for _ in range(100):
                if (work / "then.txt").exists() and (work / "then.txt").read_text().strip():
                    break
                time.sleep(0.05)
            self.assertEqual((work / "cmd.txt").read_text().strip(), "none")
            self.assertEqual((work / "then.txt").read_text().strip(), LEAD, "workshop advance after a repo command lost the token of the shell that started it")


if __name__ == "__main__":
    unittest.main()
