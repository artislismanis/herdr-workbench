import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import suite  # noqa: E402


class Launchers(unittest.TestCase):
    def test_a_denied_command_behind_a_launcher_is_refused(self):
        for argv in (["nice", "git", "push", "--force"], ["nice", "-n", "5", "gh", "pr", "merge", "1"], ["stdbuf", "-oL", "git", "push", "--force"], ["time", "git", "push", "--force"], ["timeout", "5", "nice", "pkill", "x"], ["timeout", ".5", "git", "push", "--force"], ["env", "-S", "pkill x"], ["env", "--split-string=pkill x"], ["env", "-u", "nice", "-S", "pkill x"], ["env", "-u", "nice", "--split-string=pkill x"]):
            with self.subTest(argv=argv):
                self.assertNotEqual(suite.refused(argv), "")

    def test_a_suite_behind_a_launcher_still_runs(self):
        for argv in (["nice", "pytest", "-k", "kill"], ["nice", "-n", "5", "pytest", "-k", "kill"], ["stdbuf", "-oL", "pytest", "-k", "kill"], ["timeout", ".5", "pytest", "-k", "kill"], ["env", "-u", "CI", "uv", "run", "pytest", "-q"], ["env", "CI=1", "uv", "run", "--script", "tests.py"], ["env", "CI=1", "timeout", "--signal=KILL", "60", "pytest"]):
            with self.subTest(argv=argv):
                self.assertEqual(suite.refused(argv), "")


if __name__ == "__main__":
    unittest.main()
