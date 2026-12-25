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


class OnAPullRequest(Case):
    def test_a_reply_run_with_both_reviewers_gets_past_them(self):
        self.tools.__class__ = GitTools
        self.run = self.engine.start("r", "2", self.root, "main", self.run.pipeline, self.source, pr="https://github.com/o/r/pull/1", replying=True)
        self.files = self.engine.store.files(self.run)
        self.finish()
        while self.run.stands == "working" and self.at() in SAW:
            self.finish(PASS)
        self.assertEqual((self.run.stands, self.at()), ("working", "qa"), self.run.reason)


if __name__ == "__main__":
    unittest.main()
