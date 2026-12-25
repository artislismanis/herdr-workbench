"""The Principal can't merge a PR that is due a second check and has no record of one: features/second_check.md."""

import isolation  # noqa: F401
import contextlib
import io
import json
import random
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_second_check as checks  # noqa: E402  a module, so its tests don't run again here
from workshop.features import second_check  # noqa: E402
from workshop.launch import begin  # noqa: E402
from workshop.merging import hold, merge  # noqa: E402
from workshop.shell import ToolError  # noqa: E402

URL, NEXT = checks.URL, checks.NEXT
BRANCH = "workshop/de-1"
RISKS = ("low", "medium", "high")
CELLS = [f"S-{risk}" for risk in RISKS]


class LeadMerges(checks.Checks):
    """Each merge here goes through the real rating of the PR, which reads the labels of its work item."""

    listed_merge = checks.Lands.listed_merge

    def setUp(self):
        super().setUp()
        self.cfg["repos"]["repo"]["without_me"] = {"merge": CELLS, "admin": CELLS}
        self.landed = []
        self.label("low")
        self.source.labels = lambda key: self.labels
        self.tools.closes = lambda url: {"DE-1": self.labels}
        self.tools.branches = {URL: BRANCH}

    def label(self, risk):
        self.labels = ["size-s", f"risk-{risk}"]

    def restart(self, cell="S-medium"):
        self.engine.start("repo", "DE-1", self.root, "main", checks.to_draft(), self.source, restart=True, cell=cell)
        self.assertEqual((self.run_().pr, self.run_().branch), ("", BRANCH))

    def restart_as_analysis(self):
        """The real start of a work item that has the analysis label, which a restart reads again."""
        work_item = mock.Mock(**{"lacks.return_value": "", "analysis.return_value": True, "size.return_value": "S"})
        with mock.patch("workshop.launch.prepare_source", return_value=work_item):
            run = begin(self.engine, self.cfg, "repo", "DE-1", restart=True)
        self.assertEqual((run.analysing, run.cell, run.pr, run.branch), (True, "analysis-S", "", BRANCH))

    def saved(self):
        root = self.engine.store.root
        return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()}

    def lead(self, url=URL):
        self.github(draft=False)
        self.tools.merge = lambda url, admin, sha: self.landed.append(url)
        with mock.patch("workshop.merging.repo_of", return_value=("repo", "9")), contextlib.redirect_stdout(io.StringIO()):
            merge(self.engine, self.cfg, url)

    def refused(self, url=URL, why="pull/9 waits for you: it has no second check yet"):
        with self.assertRaisesRegex(ToolError, why) as said:
            self.lead(url)
        self.assertEqual(self.landed, [])
        return str(said.exception)

    def merges(self, url=URL):
        self.lead(url)
        self.assertEqual(self.landed, [url])

    def restarted(self):
        """Its cell alone gives the listed risk, and its link to the PR has gone."""
        self.delivery(stands="finished")
        self.restart()

    def labelled(self):
        """A label alone gives the listed risk."""
        self.delivery(cell="S-low", stands="finished")
        self.label("medium")

    def both(self):
        self.labelled()
        self.restart("S-low")

    def analysed(self):
        """Its old cell alone gave the listed risk, and its new one holds none."""
        self.delivery(stands="finished")
        self.restart_as_analysis()

    def labelled_and_analysed(self):
        self.labelled()
        self.restart_as_analysis()

    def each(self):
        for case in (self.restarted, self.labelled, self.both, self.analysed, self.labelled_and_analysed):
            with self.subTest(case.__name__):
                self.setUp()
                case()
                self.assertEqual(self.verdicts(), {})
                yield case


class Refused(LeadMerges):
    def test_a_run_restarted_before_the_first_tick(self):
        self.restarted()
        self.refused()

    def test_a_risk_that_only_a_label_gives(self):
        self.labelled()
        self.refused()

    def test_a_restarted_run_whose_risk_only_a_label_gives(self):
        self.both()
        self.refused()

    def test_a_run_restarted_as_an_analysis(self):
        self.analysed()
        self.refused()

    def test_a_run_restarted_as_an_analysis_twice(self):
        self.analysed()
        self.restart_as_analysis()
        self.refused()

    def test_a_run_of_the_repos_own_pipeline_restarted_as_an_analysis(self):
        self.delivery(cell="", risk="medium", stands="finished")
        self.restart_as_analysis()
        self.refused()

    def test_an_analysis_whose_risk_only_a_label_gives(self):
        self.labelled_and_analysed()
        self.refused()

    def test_no_check_starts_on_an_analysis(self):
        self.labelled_and_analysed()
        self.refused()
        self.tick()
        self.assertEqual(self.checks(), [])
        self.refused()

    def test_a_pr_above_it_in_the_stack(self):
        for _ in self.each():
            self.tools.below = (URL,)
            self.refused(NEXT)

    def test_a_merge_the_lead_listed(self):
        for _ in self.each():
            answer, asked, merged = self.listed_merge()
            self.assertEqual(merged, [])
            self.assertIn("it has no second check yet", str(answer.call_args_list + asked.call_args_list))

    def test_a_dropped_run(self):
        self.engine.drop(self.delivery(cell="S-low", stands="stop"))
        self.label("high")
        self.refused()

    def test_a_run_an_older_workshop_restarted(self):
        self.restarted()
        path = self.engine.store.path("repo", "DE-1")
        saved = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps({name: value for name, value in saved.items() if name not in ("check_due", "check_tried", "risk")}), encoding="utf-8")
        self.refused()

    def test_a_second_try_says_the_same_and_saves_nothing_more(self):
        for _ in self.each():
            first, before = self.refused(), self.saved()
            self.assertEqual((self.refused(), self.saved(), self.checks()), (first, before, []))

    def test_no_answer_from_github_lands_nothing_and_a_later_try_works(self):
        gone = mock.Mock(side_effect=ToolError("no answer"))
        for _ in self.each():
            for asked, name in [(self.source, "labels")] if self.run_().pr else [(self.tools, "closes"), (self.tools, "head_branch")]:
                with mock.patch.object(asked, name, gone):
                    self.refused(why="no answer")
            self.refused()

    def test_the_label_goes_down_after_a_refusal(self):
        self.labelled()
        self.refused()
        self.label("low")
        self.refused()

    def test_the_next_tick_starts_the_check_and_its_safe_lets_the_lead_merge(self):
        self.labelled()
        self.tick()
        self.assertEqual(self.checks(), [])
        self.refused()
        self.tick()
        self.report(checks.SAFE)
        self.merges()

    def test_a_restarted_run_gets_its_check_once_its_reviews_pass(self):
        self.both()
        self.refused()
        run = self.run_()
        run.stands, run.step = "finished", len(run.pipeline["steps"])
        self.engine.save(run)
        self.tools.pr = URL  # the branch still has its PR
        self.tick()
        self.report(checks.SAFE)
        self.merges()


class Merges(LeadMerges):
    def test_a_risk_the_list_leaves_out(self):
        for name, restart in (("as it ran", lambda: None), ("restarted", lambda: self.restart("S-low")), ("restarted as an analysis", self.restart_as_analysis)):
            with self.subTest(name):
                self.setUp()
                self.delivery(cell="S-low", stands="finished")
                restart()
                self.merges()

    def test_a_repo_with_no_second_check(self):
        for _ in self.each():
            del self.cfg["repos"]["repo"]["second_check"]
            self.tools.head_branch = mock.Mock(side_effect=AssertionError("asked GitHub"))
            self.merges()

    def test_a_pr_no_run_builds_for_a_work_item_with_a_run(self):
        for branch in ("mine", ""):  # nothing for a fork
            with self.subTest(branch):
                self.setUp()
                self.both()
                self.tools.branches = {URL: branch}
                self.merges()

    def test_a_merge_by_the_person_asks_nothing_more(self):
        for _ in self.each():
            self.engine.person = True
            self.tools.head_branch = self.tools.closes = self.source.labels = mock.Mock(side_effect=AssertionError("asked"))
            self.merges()


class Reads(LeadMerges):
    def test_the_branch_is_read_once_however_many_runs_there_are(self):
        self.restarted()
        for number in range(2, 6):
            self.engine.store.save(type(self.run_())(**{**self.run_().__dict__, "key": f"DE-{number}", "branch": f"workshop/de-{number}", "landed": "dropped"}))
        self.tools.head_branch = mock.Mock(return_value=BRANCH)
        self.refused()
        self.tools.head_branch.assert_called_once_with(URL)

    def test_a_linked_run_needs_no_read_of_the_branch(self):
        self.labelled()
        self.tools.head_branch = mock.Mock(side_effect=AssertionError("asked GitHub"))
        self.refused()

    def test_the_list_of_decisions_asks_nothing(self):
        for _ in self.each():
            asked = mock.Mock(side_effect=AssertionError("asked"))
            self.source.labels = asked
            with mock.patch.multiple(self.tools, head_branch=asked, find_pr=asked, closes=asked, checks=asked, pr_state=asked, health=asked, open_below=asked):
                second_check.bars(self.engine, self.cfg, "repo", URL, "one")
            asked.assert_not_called()


class SameAsTheTick(LeadMerges):
    def test_the_lead_and_the_tick_agree_on_which_prs_are_due(self):
        for cell in RISKS:
            for label in RISKS:
                for prepared in ("", *RISKS):
                    due = max((cell, label, prepared or "low"), key=RISKS.index) != "low"
                    with self.subTest(cell=cell, label=label, prepared=prepared):
                        self.assertEqual((self.by_tick(cell, label, prepared), self.by_lead(cell, label, prepared)), (due, due))

    def rated(self, cell, label, prepared):
        self.setUp()
        self.delivery(cell=f"S-{cell}", stands="finished")
        self.label(label)
        if prepared:
            self.engine.store.note("repo", "prep-DE-1", "rated", risk=prepared, by="you", suggested="")

    def by_tick(self, *risks):
        self.rated(*risks)
        self.github()
        with mock.patch("workshop.merging.repo_of", return_value=("repo", "9")):
            return hold(self.engine, self.cfg, URL, "one") == ("held", second_check.NONE_YET)

    def by_lead(self, *risks):
        self.rated(*risks)
        self.github(draft=False)
        return bool(second_check.refusal(self.engine, self.cfg, "repo", URL, "one"))


class AnyOrder(LeadMerges):
    def test_no_order_of_restarts_drops_ticks_and_labels_lands_a_due_pr_with_no_record(self):
        went = []
        for seed in range(150):
            with self.subTest(seed=seed):
                went.append(self.play(random.Random(seed)))
        self.assertEqual({True, False}, set(went))  # both answers came up, or this proves nothing

    def twice(self):
        """A try by the Principal, and a second one where the first is refused, which must change nothing."""
        checks = self.checks()
        try:
            self.lead()
        except ToolError as refused:
            before = self.saved()
            with self.assertRaises(ToolError) as again:
                self.lead()
            self.assertEqual(str(again.exception), str(refused))
            self.assertEqual((self.saved(), self.checks()), (before, checks))

    def play(self, rng):
        """One mix of moves, with a try by the Principal after each. Says whether a merge went through."""
        self.setUp()
        self.full = rng.random() < 0.5
        cell, label = rng.choice(RISKS), rng.choice(RISKS)
        self.delivery(cell=f"S-{cell}", status=rng.choice(["done", "stop"]))
        self.label(label)
        for _ in range(6):
            move = rng.choice(["restart", "analysis", "drop", "tick", "label", "nothing"])
            if move == "restart":
                cell = rng.choice(RISKS)
                self.restart(f"S-{cell}")
            elif move == "analysis":  # it keeps the risk of the run before it
                self.restart_as_analysis()
            elif move == "drop" and not self.run_().landed:
                run = self.run_()
                run.stands = "stop"
                self.engine.save(run)
                self.engine.drop(run)
            elif move == "tick":
                self.tick()
            elif move == "label":
                label = rng.choice(RISKS)
                self.label(label)
            due = "low" != max(cell, label, key=RISKS.index)
            self.twice()
            if self.landed:
                self.assertFalse(due and not self.verdicts(), (move, cell, label))
                return True
            self.assertTrue(due or self.verdicts() or self.run_().check_due, "a PR due no check was refused")
        return False


if __name__ == "__main__":
    unittest.main()
