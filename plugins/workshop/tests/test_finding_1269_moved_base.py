"""A go for a merge into one branch never lands the PR on another: docs/how-to/deploy.md."""

import isolation  # noqa: F401
import contextlib
import io
import unittest
from unittest import mock

from workshop.engine_base import CI_SETTLE, MERGING
from workshop.merging import finish_merges, merge
from cli_patch import cli_patch
from fakes import Case

URL = "https://github.com/o/r/pull/9"


def check(name, state):
    return {"name": name, "state": state, "link": ""}


class MovedBase(Case):
    def test_a_base_changed_while_the_merge_waits_ends_the_go(self):
        cfg = {"repos": {"repo": {"merge": "admin", "path": str(self.root)}}}
        merged = []
        self.tools.required, self.tools.open_threads = ("ci",), lambda url: 0
        self.tools.pr = {"isDraft": True, "baseRefName": "dev", "reviewDecision": ""}
        self.tools.heads, self.tools.ci_head, self.tools.ci = ["a1"], "a1", [check("ci", "SUCCESS")]

        def leave_draft(work, url):
            self.tools.pr["isDraft"] = False
            self.tools.ci = [check("ci", "SUCCESS"), check("evals", "IN_PROGRESS")]

        self.tools.mark_ready = leave_draft
        self.tools.against_base = lambda url, head: {"behind": 0, "base": "base1", "branch": self.tools.pr["baseRefName"], "mergeable": "MERGEABLE"}
        self.tools.merge = lambda url, admin, sha: merged.append((self.tools.pr["baseRefName"], sha))
        self.engine.person, self.engine.wait = True, lambda seconds: None
        with cli_patch("repo_of", return_value=("repo", "9")), mock.patch("workshop.finishing.subprocess.Popen"), contextlib.redirect_stdout(io.StringIO()):
            merge(self.engine, cfg, URL)
            self.assertEqual(self.engine.store.read(MERGING)[URL]["branch"], "dev")
            self.tools.pr["baseRefName"] = "main"  # someone with write access changes it on GitHub, with no push
            self.tools.ci = [check("ci", "SUCCESS"), check("evals", "SUCCESS")]
            self.now, self.engine.person = self.now + CI_SETTLE + 1, False
            finish_merges(self.engine, cfg)
        self.assertEqual(merged, [])


if __name__ == "__main__":
    unittest.main()
