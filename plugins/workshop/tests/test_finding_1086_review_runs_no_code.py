"""A worktree made again where no work goes on runs no script of the branch."""

import isolation  # noqa: F401
import os
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_leftovers as leftovers_tests  # noqa: E402
from test_engine_dropping import PR, git  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.tools import Tools  # noqa: E402


@unittest.skipUnless(shutil.which("wt"), "needs the real wt")
class NoCodeOfTheBranch(leftovers_tests.ClosedTickets):
    locals().update(dict.fromkeys((name for name in dir(leftovers_tests.ClosedTickets) if name.startswith("test_"))))  # its tests run in their own file

    def scripts_run_by(self, command, step, pipeline=None, **fields):
        ran = self.root / "ran"
        (self.work / "setup.sh").write_text(f"echo setup.sh >> {ran}\n")
        git(self.work, "add", "setup.sh")
        git(self.work, "commit", "-q", "-m", "setup")
        (self.root / "bin" / "wt").unlink()
        config = self.root / "wt.toml"
        config.write_text(f'worktree-path = "{self.work}"\npre-start.setup = "sh setup.sh"\n')
        with mock.patch.dict(os.environ, {"WORKTRUNK_CONFIG_PATH": str(config)}), mock.patch.object(self.tools, "worktree", Tools().worktree):
            self.tools.pr = {"state": "CLOSED", "headRefOid": git(self.work, "rev-parse", "HEAD"), "isDraft": True}
            run = self.cleared_at(step, pipeline, **fields)
            self.source.is_closed, self.engine.person = False, True
            command(run)
        return ran.read_text() if ran.exists() else ""

    def test_a_review_of_a_stopped_run(self):
        self.assertEqual(self.scripts_run_by(self.engine.review, "ci", pr=PR), "")

    def test_a_go_at_the_last_gate(self):
        pipeline = load("ticket")
        pipeline["steps"].append({"id": "sign", "stage": "review", "kind": "gate", "report": "implement", "ask": "Fine?"})
        self.assertEqual(self.scripts_run_by(self.engine.approve, "sign", pipeline, status="waiting", pr=PR), "")


if __name__ == "__main__":
    unittest.main()
