import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cli_patch import cli_patch  # noqa: E402
from fakes import Case  # noqa: E402
from workshop.engine_base import DROPPED  # noqa: E402
from workshop.merging import finish_merges, merge  # noqa: E402
from workshop.shell import ToolError  # noqa: E402

URL = "https://github.com/o/r/pull/9"
GREEN = [{"name": "ci", "state": "SUCCESS", "link": ""}]


class ReasonAfterUpdate(Case):
    """Your go on a PR nobody has to review is kept while its branch is brought up to date: features/land.md."""

    def why_dropped(self, **after):
        cfg = {"lead": {"act": ["merge"]}, "repos": {"repo": {"path": str(self.root)}}}
        patch = cli_patch("repo_of", return_value=("repo", "9"))
        patch.start()
        self.addCleanup(patch.stop)
        gap = {"behind": 1, "base": "b1", "branch": "main", "mergeable": "MERGEABLE", "files": None, "theirs": None}
        merged = []
        self.engine.person = True
        self.tools.pr = {"isDraft": False, "reviewDecision": "", "baseRefName": "main"}
        self.tools.heads, self.tools.ci_head, self.tools.ci, self.tools.required = ["a1"], "a1", GREEN, ("ci",)
        self.tools.open_threads = lambda url: 0
        self.tools.against_base = lambda url, head: dict(gap)
        self.tools.merge = lambda url, admin, sha: merged.append(sha)
        merge(self.engine, cfg, URL)
        gap["behind"] = 0
        self.tools.ci_head, self.tools.parented = "a2", {"a2": ["a1", "b1"]}
        self.tools.took_base = lambda *args: True
        for name, value in after.items():
            setattr(self.tools, name, value)
        self.engine.person = False
        later = self.engine.clock() + 600
        self.engine.clock = lambda: later
        finish_merges(self.engine, cfg)
        self.assertEqual(merged, [])
        return self.engine.store.read(DROPPED)[URL]["why"]

    def test_changes_requested_during_the_update_are_the_reason_given(self):
        self.assertIn("has changes requested", self.why_dropped(blocked=("them",)))

    def test_an_unread_approval_rule_is_the_reason_given(self):
        self.assertIn("can't read whether main asks for a review", self.why_dropped(asks_review=ToolError("HTTP 502")))


if __name__ == "__main__":
    unittest.main()
