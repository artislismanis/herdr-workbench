"""A go never lands a PR put below yours, nor yours on a base changed as the wait ends: docs/how-to/deploy.md."""

import isolation  # noqa: F401
import contextlib
import io
import unittest
from unittest import mock

from workshop.engine_base import CI_SETTLE, MERGING
from workshop.merging import finish_merges, merge
from cli_patch import cli_patch
from fakes import Case

URL, SLIPPED = "https://github.com/o/r/pull/9", "https://github.com/o/r/pull/10"


def check(name, state):
    return {"name": name, "state": state, "link": ""}


class SlippedBelow(Case):
    def test_a_pr_put_below_yours_while_the_merge_waits_never_lands_with_it(self):
        cfg = {"repos": {"repo": {"merge": "admin", "path": str(self.root)}}}
        landed = []
        self.tools.required, self.tools.open_threads = ("ci",), lambda url: 0
        self.tools.pr = {"isDraft": True, "baseRefName": "main", "reviewDecision": ""}
        self.tools.heads, self.tools.ci_head, self.tools.ci = ["a1"], "a1", [check("ci", "SUCCESS")]

        def leave_draft(work, url):
            self.tools.pr["isDraft"] = False
            self.tools.ci = [check("ci", "SUCCESS"), check("evals", "IN_PROGRESS")]

        def update(url, expected):  # GitHub merges the branch of the slipped PR into yours
            self.tools.ci_head, self.tools.stale, self.tools.parented = "a2", 0, {"a2": ["a1", "base1"]}

        self.tools.mark_ready, self.tools.update_branch = leave_draft, update
        self.tools.against_base = lambda url, head: {"behind": self.tools.stale, "base": "base1", "branch": self.tools.pr["baseRefName"], "mergeable": "MERGEABLE"}
        self.tools.merge = lambda url, admin, sha: landed.extend([*self.tools.below, url])  # as GitHub merges the open layers below with it
        self.engine.person, self.engine.wait = True, lambda seconds: None
        with cli_patch("repo_of", return_value=("repo", "9")), mock.patch("workshop.finishing.subprocess.Popen"), contextlib.redirect_stdout(io.StringIO()):
            merge(self.engine, cfg, URL)
            self.assertIn(URL, self.engine.store.read(MERGING))
            self.tools.pr["baseRefName"] = "slipped"  # what gh stack link 10 9 does, with no push to yours
            self.tools.stacked, self.tools.below, self.tools.stale = True, (SLIPPED,), 1
            self.tools.ci = [check("ci", "SUCCESS"), check("evals", "SUCCESS")]
            self.engine.person = False
            for _ in range(3):
                self.now += CI_SETTLE + 1
                finish_merges(self.engine, cfg)
        self.assertEqual(landed, [])

    def test_a_draft_given_another_base_as_the_wait_ends_never_lands_there(self):
        cfg = {"repos": {"repo": {"merge": "admin", "path": str(self.root)}}}
        landed = []
        self.tools.required, self.tools.open_threads = ("ci",), lambda url: 0
        self.tools.pr = {"isDraft": True, "baseRefName": "main", "reviewDecision": ""}
        self.tools.heads, self.tools.ci_head, self.tools.ci = ["a1"], "a1", [check("ci", "SUCCESS")]
        waiting = [check("ci", "SUCCESS"), check("evals", "IN_PROGRESS")]

        def leave_draft(work, url):
            self.tools.pr["isDraft"] = False
            self.tools.ci = waiting

        def change(*names):  # after the look has read the PR and before merge() reads it again
            self.tools.look_alikes = lambda *names: None
            self.tools.pr |= {"isDraft": True, "baseRefName": "release"}

        self.tools.mark_ready = leave_draft
        self.tools.against_base = lambda url, head: {"behind": 0, "base": "base1", "branch": self.tools.pr["baseRefName"], "mergeable": "MERGEABLE"}
        self.tools.merge = lambda url, admin, sha: landed.append(self.tools.pr["baseRefName"])
        self.engine.person, self.engine.wait = True, lambda seconds: None
        with cli_patch("repo_of", return_value=("repo", "9")), mock.patch("workshop.finishing.subprocess.Popen"), contextlib.redirect_stdout(io.StringIO()):
            merge(self.engine, cfg, URL)
            self.assertIn(URL, self.engine.store.read(MERGING))
            waiting = self.tools.ci = [check("ci", "SUCCESS"), check("evals", "SUCCESS")]
            self.tools.look_alikes, self.engine.person = change, False
            for _ in range(3):
                self.now += CI_SETTLE + 1
                finish_merges(self.engine, cfg)
        self.assertEqual(self.tools.pr["baseRefName"], "release")
        self.assertEqual(landed, [])


if __name__ == "__main__":
    unittest.main()
