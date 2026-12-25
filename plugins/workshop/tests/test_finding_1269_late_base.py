"""A base changed once the merge has begun never gets your go: docs/how-to/deploy.md."""

import isolation  # noqa: F401
import contextlib
import io
import unittest
from unittest import mock

from workshop.merging import merge
from workshop.tools import ToolError
from cli_patch import cli_patch
from fakes import Case

URL = "https://github.com/o/r/pull/9"


class LateBase(Case):
    def setUp(self):
        super().setUp()
        self.landed, self.refusals = [], []
        self.tools.required, self.tools.open_threads = ("ci",), lambda url: 0
        self.tools.pr = {"isDraft": False, "baseRefName": "main", "reviewDecision": ""}
        self.tools.heads, self.tools.ci_head, self.tools.ci = ["a1"], "a1", [{"name": "ci", "state": "SUCCESS", "link": ""}]
        self.tools.against_base = self.gap
        self.tools.merge = self.land
        self.engine.person, self.engine.wait = True, lambda seconds: None

    def gap(self, url, head):
        return {"behind": 0, "base": "base1", "branch": self.tools.pr["baseRefName"], "mergeable": "MERGEABLE"}

    def land(self, url, admin, sha):
        if self.refusals:
            raise ToolError(self.refusals.pop())
        self.landed.append(self.tools.pr["baseRefName"])

    def release(self, *_):  # someone with write access changes the base on GitHub, with no push
        self.tools.pr["baseRefName"] = "release"

    def go(self):
        cfg = {"repos": {"repo": {"merge": "admin", "path": str(self.root)}}}
        with cli_patch("repo_of", return_value=("repo", "9")), mock.patch("workshop.finishing.subprocess.Popen"), contextlib.redirect_stdout(io.StringIO()), contextlib.suppress(ToolError):
            merge(self.engine, cfg, URL)

    def test_a_go_with_no_change_of_base_still_merges_after_a_refusal(self):
        self.refusals = ["Base branch was modified"]
        self.go()
        self.assertEqual(self.landed, ["main"])

    def test_a_base_changed_before_the_second_try_never_gets_the_go(self):
        self.refusals, self.engine.wait = ["Base branch was modified"], self.release
        self.go()
        self.assertEqual((self.tools.pr["baseRefName"], self.landed), ("release", []))

    def test_a_base_changed_after_it_was_read_never_gets_the_go(self):
        def read_then_changed(url, head):
            found = self.gap(url, head)
            self.release()
            return found

        self.tools.against_base = read_then_changed
        self.go()
        self.assertEqual((self.tools.pr["baseRefName"], self.landed), ("release", []))


if __name__ == "__main__":
    unittest.main()
