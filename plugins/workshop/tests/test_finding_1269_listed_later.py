"""A listed PR your go refused gets no new go for another base as the list is carried on: docs/how-to/deploy.md."""

import isolation  # noqa: F401
import contextlib
import io
import json
import unittest
from unittest import mock

from workshop.engine_base import MERGING
from workshop.merging import cancel, merge_listed
from cli_patch import cli_patch
from fakes import Case, to_draft

PUSHED, WAITS = "https://github.com/o/r/pull/9", "https://github.com/o/r/pull/8"


class ListedLater(Case):
    def setUp(self):
        super().setUp()
        self.landed, self.bases, self.heads = [], {PUSHED: "main", WAITS: "main"}, {PUSHED: "b2", WAITS: "a1"}
        self.cfg = {"repos": {"repo": {"merge": "admin", "path": str(self.root)}}}
        self.tools.required, self.tools.open_threads = ("ci",), lambda url: 0
        self.tools.pr_state = lambda url, fresh=False: {"state": "OPEN", "isDraft": False, "baseRefName": self.bases[url], "reviewDecision": ""}
        self.tools.checks = lambda url: (self.heads[url], [{"name": "ci", "state": "SUCCESS", "link": ""}])
        self.tools.against_base = lambda url, head: {"behind": 0, "base": "base1", "branch": self.bases[url], "mergeable": "MERGEABLE"}
        self.tools.merge = lambda url, admin, sha: self.landed.append((url, self.bases[url]))
        self.tools.approve = lambda url, body: None
        self.engine.person, self.engine.wait, self.engine.answer = True, lambda seconds: None, mock.Mock()

    def carried_on(self, base):
        """Your go on two PRs. One was pushed to, so it is refused. It is put back to the commit you approved, with this base, and then you cancel the other."""
        lister = self.engine.start("repo", "DE-0", self.root, "main", to_draft(), self.source)
        folder = self.engine.store.files(lister)
        (folder / "merges.md").write_text(f"{PUSHED}\n{WAITS}\n", encoding="utf-8")
        (folder / "merge-heads.json").write_text(json.dumps({PUSHED: "a1", WAITS: "a1"}), encoding="utf-8")
        self.engine.store.write(MERGING, {WAITS: {"approved": "a1", "from": "a1", "base": "base1", "branch": "main", "checks": ["ci"], "since": self.now, "rounds": 0, "run": "", "ready": True}})
        with cli_patch("repo_of", return_value=("repo", "9")), contextlib.redirect_stdout(io.StringIO()):
            self.assertIn(f"Waiting on checks: {WAITS}", merge_listed(self.engine, self.cfg, lister))
            self.assertEqual(self.landed, [])
            self.heads[PUSHED], self.bases[PUSHED] = "a1", base
            cancel(self.engine, self.cfg, WAITS)

    def test_a_base_changed_since_your_go_is_never_merged_into(self):
        self.carried_on("release")
        self.assertNotIn((PUSHED, "release"), self.landed)


if __name__ == "__main__":
    unittest.main()
