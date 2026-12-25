"""A second `merge-listed` after the base changed is a go for the new base: docs/how-to/deploy.md."""

import isolation  # noqa: F401
import contextlib
import io
import os
import unittest
from unittest import mock

from workshop.__main__ import main
from cli_patch import cli_patch
from test_merge_wait import Waits, check


class SecondListedGo(Waits):
    def release(self):
        self.tools.pr["baseRefName"] = "release"
        self.tools.against_base = lambda url, head: {"behind": self.tools.stale, "base": "base1", "branch": "release", "mergeable": "MERGEABLE"}

    def test_a_go_while_an_update_waits_holds_for_a_check_of_the_new_base(self):
        self.tools.stale = 1
        self.go()
        self.release()
        self.tools.required_checks = lambda url, branch: ["ci", "rel"] if branch == "release" else ["ci"]
        self.go()
        self.tools.stale, self.tools.ci_head, self.tools.parented = 0, "a2", {"a2": ["a1", "base1"]}
        self.tools.ci = [check("ci", "SUCCESS"), check("rel", "IN_PROGRESS")]
        self.tick(200)
        self.assertEqual((self.merged, self.notice()), ([], ""))
        self.tools.ci = [check("ci", "SUCCESS"), check("rel", "SUCCESS")]
        self.tick(200)
        self.assertEqual(self.merged, ["a2"])

    def test_merge_listed_again_after_the_base_changed_is_a_go_for_the_new_base(self):
        self.go()
        self.lister()
        self.release()
        config = self.root / "config.toml"
        config.write_text(f'[repos.repo]\npath = "{self.root}"\nmerge = "admin"\n', encoding="utf-8")
        env = {"WORKSHOP_CONFIG": str(config), "XDG_STATE_HOME": str(self.root), "WORKSHOP_VIA": "board"}
        with mock.patch.dict(os.environ, env), cli_patch("Engine", return_value=self.engine), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["merge-listed", "repo/DE-0"]), 0)
        self.background()
        self.assertEqual((self.merged, self.notice()), (["a1"], ""))


if __name__ == "__main__":
    unittest.main()
