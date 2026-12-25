import isolation  # noqa: F401
import io
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop import launch  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.engine_steps import _tags  # noqa: E402
from workshop.shell import Limited, Offline  # noqa: E402
from workshop.tools import ToolError  # noqa: E402
from fakes import Case, FakeSource  # noqa: E402

URL = "https://github.com/o/r/pull/9"
SIZED = ["size-m", "risk-high"]


class PrSource(FakeSource):
    labelled = SIZED

    def details(self, key):
        return {"baseRefName": "main"}

    def labels(self, key):
        return self.labelled

    def body(self, key):
        return ""


class PrRunTags(Case):
    def setUp(self):
        super().setUp()
        self.cfg = {"repos": {"repo": {"path": str(self.root)}}}
        self.source = PrSource()
        self.tools.closes = lambda url: {"7": SIZED}
        fake = mock.Mock(return_value=self.source)
        patches = [mock.patch("workshop.launch.repo_of", return_value=("repo", "9")), mock.patch("workshop.launch.make_source", fake)]
        patches += [mock.patch(f"workshop.launch.{name}", fake) for name in ("PullRequestSource", "ReplySource", "CiSource", "IndependentSource")]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def delivery(self):
        run = self.start()
        run.pr, run.stands = URL, "finished"  # no clash fix starts while it is at work
        self.engine.save(run)
        return run

    def kinds(self):
        """Each kind of run that starts from a PR, started. The agent is left out: only what it would be tagged with counts."""
        with mock.patch.object(Engine, "advance", lambda engine, run: run):
            for begin in (launch.begin_review, launch.begin_reply, launch.begin_fix_ci, launch.begin_fix_conflict):
                with self.subTest(kind=begin.__name__):
                    yield begin(self.engine, self.cfg, URL + "/")
            delivery = next((run for run in self.engine.store.all() if run.key == "DE-1"), None) or self.delivery()
            with self.subTest(kind="begin_independent"):
                yield launch.begin_independent(self.engine, self.cfg, delivery)

    def assert_tagged(self, run, cell, fix_budget=0.0):
        self.assertEqual(_tags(run, {"id": "review"})["cell"], cell)
        budget = fix_budget if run.fixing and not run.resolving else 0.0  # a CI fix takes the budget that goes with its cell's effort ladder
        self.assertEqual((run.cell, run.cell_usd, run.wants_review), ("", budget, False))

    def test_the_work_item_github_says_the_pr_closes_sizes_the_tags(self):
        for run in self.kinds():
            if not run.independent:  # it always has the run that opened the PR
                self.assert_tagged(run, "M-high", fix_budget=25)
                self.assertEqual(_tags(run, {})["ticket"], run.key)

    def test_the_run_that_opened_the_pr_comes_before_what_github_says(self):
        with mock.patch.object(Engine, "advance", lambda engine, run: run):
            self.delivery()
        self.tools.closes = mock.Mock(side_effect=AssertionError("not asked"))
        for run in self.kinds():
            self.assert_tagged(run, "M-high", fix_budget=25)

    def test_a_pr_with_no_work_item_says_so(self):
        self.tools.closes = lambda url: {}
        for run in self.kinds():
            if not run.independent:
                self.assert_tagged(run, "no work item")

    def test_a_work_item_with_no_risk_stays_none(self):
        self.tools.closes = lambda url: {"7": ["size-m"]}
        for run in self.kinds():
            if not run.independent:
                self.assert_tagged(run, "none", fix_budget=25)  # the ladder reads the work item itself, as its delivery would

    def test_a_work_item_that_cant_be_read_still_starts_the_run(self):
        for failed in (ToolError("no part in the repo"), Offline("offline"), Limited("used up")):
            with self.subTest(failed=type(failed).__name__):
                self.tools.closes = mock.Mock(side_effect=failed)
                with mock.patch.object(Engine, "advance", lambda engine, run: run), redirect_stderr(io.StringIO()) as said:
                    run = launch.begin_review(self.engine, self.cfg, URL)
                self.assert_tagged(run, "none")
                self.assertIn(str(failed), said.getvalue())
                self.engine.store.path("repo", run.key).unlink()


if __name__ == "__main__":
    unittest.main()
