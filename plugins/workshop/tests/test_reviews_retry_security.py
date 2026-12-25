import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.shell import ToolError  # noqa: E402
from test_reviews_together import PASS, SAW, Case, Tools  # noqa: E402


class GitTools(Tools):
    def touched(self, work, before, after):
        if not before or not after:
            raise ToolError("git diff-tree failed: ambiguous argument ''")
        return super().touched(work, before, after)


class RetryToSecurity(Case):
    def test_retry_to_security_from_a_later_step_gets_past_both_again(self):
        self.tools.__class__ = GitTools
        self.tools.snapshot = lambda work: f"{self.tools.build}.same"
        self.through("Done\n", PASS, PASS)
        self.assertEqual(self.at(), "qa")
        self.engine._park(self.run, "qa ran past its time limit.", "broken")
        self.run = self.engine.retry(self.run, to="security")
        while self.run.stands == "working" and self.at() in SAW:
            self.finish(PASS)
        self.assertEqual((self.run.stands, self.at()), ("working", "qa"), self.run.reason)


if __name__ == "__main__":
    unittest.main()
