import isolation  # noqa: F401
import contextlib
import fcntl
import io
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop import __main__ as cli  # noqa: E402
from workshop import risk  # noqa: E402
from workshop.__main__ import bad_commands, bad_liveness, bad_watch, flaky_for, locked, main, qa_minutes_for, repo_of, review_settings, waited  # noqa: E402
from workshop.engine import Park  # noqa: E402
from workshop.engine_base import Outlet  # noqa: E402
from workshop.launch import adrs_for, budget_for, needs_labels_for, risk_for, running  # noqa: E402
from workshop.pipeline import PipelineError, load  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.sources import MarkdownSource, PrepareSource, WorkItem  # noqa: E402
from workshop.store import SIZING, Run, Store, run_from  # noqa: E402
from cli_patch import cli_patch  # noqa: E402


class StackOn(unittest.TestCase):
    def stack_on(self, runs, repo=None, reason="blocked by DE-0."):
        engine = mock.Mock()
        found = {run.key: run for run in runs}
        engine.store.exists.side_effect = lambda name, key: key in found
        engine.store.load.side_effect = lambda name, key: found[key]
        engine.store.stacked_on.side_effect = lambda run: Store.stacked_on(engine.store, run)
        return cli.stack_on(engine, {"stack": True} if repo is None else repo, "r", reason)

    def layer(self, key, below="", **fields):
        return cli.Run(repo="r", key=key, repo_path="/x", base="main", pipeline={"steps": []}, branch=f"workshop/{key.lower()}", stands="finished", below=below, **{"pr": "u", **fields})

    def test_a_work_item_starts_on_its_blockers_open_pr(self):
        below = self.layer("DE-0")
        self.assertIs(self.stack_on([below]), below)
        issue = self.layer("3")
        self.assertIs(self.stack_on([issue], reason="blocked by #3."), issue)

    def test_a_repo_that_doesnt_stack_waits_for_the_merge(self):
        self.assertIsNone(self.stack_on([self.layer("DE-0")], repo={}))

    def test_it_waits_for_a_blocker_with_no_pr_yet_or_already_merged(self):
        self.assertIsNone(self.stack_on([self.layer("DE-0", pr="")]))
        self.assertIsNone(self.stack_on([self.layer("DE-0", merged_by="me")]))

    def test_two_blockers_or_one_workshop_doesnt_run_wait(self):
        self.assertIsNone(self.stack_on([self.layer("DE-0")], reason="blocked by DE-0, DE-5."))
        self.assertIsNone(self.stack_on([], reason="blocked by DE-0."))

    def test_a_stack_stops_at_five_layers(self):
        chain = [self.layer(f"DE-{n}", below=f"DE-{n + 1}" if n < 4 else "") for n in range(5)]
        self.assertIsNone(self.stack_on(chain))
        self.assertIsNotNone(self.stack_on(chain[1:], reason="blocked by DE-1."))

    def test_run_files_below_each_other_in_a_loop_end_the_walk(self):
        self.assertIsNotNone(self.stack_on([self.layer("DE-0", below="DE-1"), self.layer("DE-1", below="DE-0")]))

def a_run(repo, key, **fields):
    return Run(repo=repo, key=key, repo_path="", base="main", pipeline={}, **fields)

class RiskFor(unittest.TestCase):
    def test_it_takes_the_highest_label_and_reads_none_for_a_pr(self):
        labels = mock.Mock(return_value=["Risk-Medium", "risk-high"])
        source = PrepareSource(SimpleNamespace(labels=labels), {})
        find = risk_for({"repos": {"repo": {}}})
        with mock.patch("workshop.launch.prepare_source", return_value=source):
            self.assertEqual(find(a_run("repo", "DE-1")), "high")
            self.assertEqual(find(a_run("repo", "prep-DE-1", preparing=True)), "high")
            labels.assert_called_with("DE-1")
            labels.return_value = ["size-s"]
            self.assertEqual(find(a_run("repo", "DE-1")), "")
            labels.reset_mock()
            self.assertEqual(find(a_run("repo", "o/r#1", reviewing=True)), "")
            self.assertEqual(find(a_run("gone", "DE-1")), "")
            self.assertEqual(find(a_run("repo", "sweep-docs-20261223", sweeping="docs")), "")
            labels.assert_not_called()

    def test_a_work_item_named_prep_reads_its_own_label(self):
        rated = {"prep-docs": ["risk-high"], "docs": ["risk-low"]}
        source = PrepareSource(SimpleNamespace(labels=rated.__getitem__), {})
        find = risk_for({"repos": {"repo": {}}})
        with mock.patch("workshop.launch.prepare_source", return_value=source):
            for key, preparing, risk in (("prep-docs", False, "high"), ("prep-prep-docs", True, "high"), ("docs", False, "low"), ("prep-docs", True, "low")):
                with self.subTest(key=key, preparing=preparing):
                    self.assertEqual(find(a_run("repo", key, preparing=preparing)), risk)

    def test_the_command_line_hands_it_to_the_engine(self):
        home = Path(tempfile.mkdtemp())
        (home / "config.toml").write_text('[repos.repo]\npath = "/nowhere"\n')
        with mock.patch.dict("os.environ", {"WORKSHOP_CONFIG": str(home / "config.toml"), "XDG_STATE_HOME": str(home)}), cli_patch("Engine") as engine, contextlib.redirect_stdout(io.StringIO()):
            cli.main(["stats"])
        source = PrepareSource(SimpleNamespace(labels=lambda key: ["risk-high"]), {})
        with mock.patch("workshop.launch.prepare_source", return_value=source):
            self.assertEqual(engine.call_args.kwargs["risk_for"](a_run("repo", "DE-1")), "high")

class NeedsLabelsFor(unittest.TestCase):
    def test_labels_are_needed_as_the_work_item_of_the_run_needs_them(self):
        find = needs_labels_for({"repos": {"r": {"sources": [{"provider": "github"}, {"provider": "jira"}]}}})
        runs = [a_run("r", "prep-gh:7", preparing=True), a_run("r", "prep-jira:DE-1", preparing=True), a_run("gone", "7")]
        self.assertEqual([find(run) for run in runs], [True, False, False])

    def test_the_command_line_hands_it_to_the_engine(self):
        home = Path(tempfile.mkdtemp())
        (home / "config.toml").write_text('[repos.repo]\npath = "/nowhere"\nsources = [{ provider = "github" }]\n')
        with mock.patch.dict("os.environ", {"WORKSHOP_CONFIG": str(home / "config.toml"), "XDG_STATE_HOME": str(home)}), cli_patch("Engine") as engine, contextlib.redirect_stdout(io.StringIO()):
            cli.main(["stats"])
        self.assertTrue(engine.call_args.kwargs["needs_labels_for"](a_run("repo", "7")))

class StartOnAStack(unittest.TestCase):
    """A start by hand stacks a blocked work item as the tick does."""

    def begin(self, reason, stack=True, **kwargs):
        engine = mock.Mock()
        engine.store.rated.return_value = ""
        below = cli.Run(repo="r", key="DE-0", repo_path="/x", base="main", pipeline={"steps": []}, branch="workshop/de-0", pr="u")
        engine.store.exists.side_effect = lambda name, key: key == "DE-0"
        engine.store.load.return_value = below
        engine.store.stacked_on.return_value = []
        with cli_patch("make_source") as work_items, cli_patch("load"):
            work_items.return_value.guard.return_value = reason
            cli.begin(engine, {"repos": {"r": {"path": "/x", "stack": stack}}}, "r", "DE-1", **kwargs)
        return engine.start.call_args

    def test_a_work_item_blocked_by_an_open_pr_starts_on_its_branch(self):
        call = self.begin("blocked by DE-0.", override=True, restart=True)
        self.assertEqual((call.args[3], call.kwargs["below"]), ("workshop/de-0", "DE-0"))

    def test_otherwise_it_starts_on_the_base(self):
        for call in (self.begin(""), self.begin("blocked by DE-0.", stack=False), self.begin("blocked by DE-0, DE-5.")):
            self.assertEqual((call.args[3], call.kwargs["below"]), ("main", ""))

class Commands(unittest.TestCase):
    def check(self, **repo):
        return bad_commands({"repos": {"r": repo}})

    def test_strings_and_lists_pass(self):
        self.assertEqual(self.check(), "")
        self.assertEqual(self.check(qa_minutes=1, commands={"qa": ["a", "b"], "preflight": "c", "ci": "d", "logs": ["e"]}), "")

    def test_what_a_run_couldnt_use_is_named(self):
        for command in ("", " ", [], ["a", ""], ["a", 1], 3):
            self.assertIn("repos.r.commands.qa ", self.check(commands={"qa": command}), command)
        self.assertIn("repos.r.commands.ci ", self.check(commands={"ci": ["a"]}))
        self.assertIn("repos.r.commands must be a table", self.check(commands="make test"))

    def test_qa_minutes_is_a_whole_number_of_1_or_more(self):
        for minutes in (0, -1, 1.5, "30", True):
            self.assertIn("repos.r.qa_minutes", self.check(qa_minutes=minutes), minutes)

    def test_flaky_checks_are_a_list_of_names(self):
        self.assertEqual(self.check(flaky_checks=["e2e-nightly"]), "")
        for names in ("e2e", [""], [" "], [1], {"a": 1}):
            self.assertIn("repos.r.flaky_checks", self.check(flaky_checks=names), names)
        find = flaky_for({"repos": {"r": {"flaky_checks": ["e2e"]}}})
        self.assertEqual([find(SimpleNamespace(repo=name)) for name in ("r", "gone")], [["e2e"], []])

    def test_qa_minutes_is_the_runs_repos_own(self):
        find = qa_minutes_for({"repos": {"r": {"qa_minutes": 90}}})
        self.assertEqual([find(SimpleNamespace(repo=name)) for name in ("r", "gone")], [90, 0])

class Liveness(unittest.TestCase):
    def test_quiet_and_prompt_minutes_are_whole_numbers_of_1_or_more(self):
        self.assertEqual((bad_liveness({}), bad_liveness({"quiet_minutes": 30, "prompt_minutes": 5})), ("", ""))
        for key in ("quiet_minutes", "prompt_minutes"):
            for minutes in (0, -1, 1.5, "30", True):
                self.assertIn(key, bad_liveness({key: minutes}), minutes)

class SweepByHand(unittest.TestCase):
    def begin(self, runs, exists=False):
        engine = mock.Mock()
        engine.clock.return_value = 86400.0
        engine.store.read.return_value = {}
        engine.store.all.return_value = runs
        engine.store.exists.return_value = exists
        with cli_patch("make_source"), cli_patch("load"):
            cli.begin_sweep(engine, {"repos": {"r": {"path": "/x"}}}, "r", "docs")
        return engine.start.call_args.kwargs

    def test_one_already_run_today_runs_again(self):
        self.assertTrue(self.begin([mock.Mock(repo="r", sweeping="docs", landed="dropped")], exists=True)["restart"])

    def test_one_still_going_is_not_doubled(self):
        with self.assertRaisesRegex(cli.Park, "still going"):
            self.begin([mock.Mock(repo="r", sweeping="docs", landed="", key="sweep-docs-19700101")])

class SweepBrief(unittest.TestCase):
    def test_what_you_declined_reaches_the_next_sweeps_brief(self):
        state = tempfile.mkdtemp()
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": state}), cli_patch("make_source") as work_items:
            work_items.return_value.backlog.return_value = []
            store = cli.Store(cli.state_root())
            store.write(cli.SWEEPS, {"r/docs": {"declined": ["Add docs"]}})
            run = mock.Mock(repo="r", sweeping="docs", preparing=False)
            source = cli.source_for({"repos": {"r": {"path": "/x"}}})(run)
            self.assertIn("Add docs", source.get("k").body)

class Sweeping(unittest.TestCase):
    NOW = 100 * 86400.0

    def setUp(self):
        self.engine = mock.Mock()
        self.engine.clock.return_value = self.NOW
        self.engine.store.read.return_value = {}
        self.engine.store.all.return_value = []
        self.engine.throttle.hold_new.return_value = ""
        self.begin = cli_patch("begin_sweep").start()
        self.addCleanup(mock.patch.stopall)

    def due(self, last=0.0, every="weekly", max_active=2):
        if last:
            self.engine.store.read.return_value = {"r/docs": {"last": self.NOW - last * 86400}}
        cli.start_sweeps(self.engine, {"repos": {"r": {"sweeps": {"docs": every}}}, "max_active": max_active})
        return self.begin.call_count

    def test_a_new_sweep_is_due(self):
        self.assertEqual(self.due(), 1)

    def test_weekly_waits_a_week(self):
        self.assertEqual(self.due(6.9), 0)
        self.assertEqual(self.due(7), 1)

    def test_monthly_waits_a_month(self):
        self.assertEqual(self.due(7, "monthly"), 0)
        self.assertEqual(self.due(30, "monthly"), 1)

    def test_a_sweep_waits_for_a_free_slot(self):
        self.engine.store.all.return_value = [mock.Mock(stands="working", preparing=False, sweeping="", landed="", repo="r", wake_at=0.0, queued_at=0.0, your_turn=False)]
        self.assertEqual(self.due(max_active=1), 0)

    def test_limits_hold_a_sweep_back(self):
        self.engine.throttle.hold_new.return_value = "held"
        self.assertEqual(self.due(), 0)

    def test_an_unanswered_sweep_isnt_joined_by_another(self):
        self.engine.store.all.return_value = [mock.Mock(stands="wait", preparing=False, sweeping="docs", landed="", repo="r")]
        self.assertEqual(self.due(30), 0)

    def test_a_manual_sweep_never_starts_by_itself(self):
        self.assertEqual(self.due(every="manual"), 0)

    def test_an_unknown_cadence_says_so(self):
        with self.assertRaisesRegex(KeyError, "weekly, monthly or manual"):
            self.due(every="daily")

class Preparing(unittest.TestCase):
    def setUp(self):
        self.engine = mock.Mock()
        self.engine.store.exists.return_value = False
        self.engine.store.read.return_value = {}
        self.source = mock.Mock()
        self.source.stages.return_value = []
        self.source.in_queue.return_value = False
        self.source.size.return_value = ""
        self.source.risk.return_value = ""
        self.source.guard.return_value = ""
        patches = [cli_patch("make_source"), cli_patch("PrepareSource", return_value=self.source)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def begin(self, work_item, repos=("r",)):
        cli.begin_prepare(self.engine, {"repos": {name: {"path": "/x"} for name in repos}}, work_item)
        return self.engine.start.call_args

    def stage(self):
        call = self.begin("r/7")
        return [step["id"] for step in call.args[4]["steps"][call.kwargs["at"] : call.kwargs["until"]]]

    def test_it_runs_beside_the_work_item_not_as_it(self):
        call = self.begin("r/7")
        self.assertEqual(call.args[:2], ("r", "prep-7"))
        self.assertTrue(call.kwargs["preparing"])

    def test_words_are_an_idea_that_becomes_a_work_item_first(self):
        self.source.create.return_value = "12"
        with cli_patch("make_source") as work_items:
            work_items.return_value.create.return_value = "12"
            call = self.begin("Let people greet a team")
        work_items.return_value.create.assert_called_once_with("Let people greet a team", "Let people greet a team")
        self.assertEqual(call.args[:2], ("r", "prep-12"))

    def test_a_long_idea_makes_a_short_title(self):
        with cli_patch("make_source") as work_items:
            work_items.return_value.create.return_value = "12"
            self.begin("Greet a team. It should work for any size of team, and read names from a file if asked.")
        title, body = work_items.return_value.create.call_args.args
        self.assertEqual(title, "Greet a team")
        self.assertIn("read names from a file", body)

    def test_an_idea_can_name_its_repo(self):
        with cli_patch("make_source") as work_items:
            work_items.return_value.create.return_value = "12"
            call = self.begin("b/Greet a team", ("a", "b"))
        self.assertEqual(call.args[0], "b")

    def test_a_jira_key_is_a_work_item_not_an_idea(self):
        self.assertEqual(self.begin("AB-12").args[1], "prep-AB-12")

    def test_an_idea_with_a_slash_in_it_stays_whole(self):
        with cli_patch("make_source") as work_items:
            work_items.return_value.create.return_value = "12"
            self.begin("Support and/or in filters")
        self.assertEqual(work_items.return_value.create.call_args.args[0], "Support and/or in filters")

    def test_a_bare_number_means_your_only_repo(self):
        self.assertEqual(self.begin("7").args[0], "r")

    def test_two_repos_need_naming(self):
        with self.assertRaisesRegex(KeyError, "repo/key"):
            self.begin("7", ("a", "b"))

    def test_a_work_item_past_requirements_starts_at_design(self):
        self.source.stages.return_value = ["planned"]
        self.assertEqual(self.stage(), ["interview-work-item-design"])

    def test_a_new_work_item_does_only_the_requirements(self):
        self.assertEqual(self.stage(), ["interview-work-item-requirements"])
        self.assertEqual(self.engine.start.call_args.args[4]["name"], "large")

    def test_a_designed_work_item_goes_to_the_queue_talk(self):
        self.source.stages.return_value = ["planned", "designed"]
        self.assertEqual(self.stage(), ["queue"])

    def test_a_work_item_in_delivery_is_refused(self):
        self.engine.store.exists.side_effect = lambda repo, key: key == "7"
        with self.assertRaisesRegex(KeyError, "already"):
            self.begin("r/7")

    def test_a_finished_prepare_can_run_again(self):
        self.engine.store.exists.side_effect = lambda repo, key: key == "prep-7"
        self.engine.store.load.return_value = mock.Mock(landed="prepared")
        self.assertTrue(self.begin("r/7").kwargs["restart"])

    def test_preparing_never_takes_a_delivery_slot(self):
        self.engine.store.all.return_value = [mock.Mock(stands="working", preparing=True), mock.Mock(stands="working", preparing=False, wake_at=0.0, queued_at=0.0, your_turn=False)]
        self.assertEqual(len(running(self.engine)), 1)

    def test_a_work_item_being_prepared_isnt_started(self):
        self.engine.store.exists.return_value = True
        self.engine.store.load.return_value = mock.Mock(landed="")
        self.assertTrue(cli.being_prepared(self.engine, "r", "7"))
        self.engine.store.load.return_value = mock.Mock(landed="prepared")
        self.assertFalse(cli.being_prepared(self.engine, "r", "7"))

class Sized(unittest.TestCase):
    """What the size tests share: a real log and state, with the work item and the engine faked."""

    CFG = {"repos": {"r": {"path": "/x"}}}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.engine = mock.Mock()
        self.engine.store = Store(self.root)
        self.inner = mock.Mock(label="ai")
        self.inner.labels.return_value = []
        self.inner.closed.return_value = False
        self.inner.get.return_value = WorkItem("7", "Fix a typo", "In the README.")
        self.inner.create.return_value = "12"
        patch = cli_patch("make_source", return_value=self.inner)
        patch.start()
        self.addCleanup(patch.stop)

    def tagged(self):
        return [call.args[1] for call in self.inner.tag.call_args_list]

    def events(self, kind):
        return [e for e in self.engine.store.history() if e.get("held_as", e["type"]) == kind]

class PreparingBySize(Sized):
    def begin(self, size="", work_item="r/7", risk=""):
        with contextlib.redirect_stdout(io.StringIO()):
            return cli.begin_prepare(self.engine, self.CFG, work_item, size, risk)

    def started(self):
        call = self.engine.start.call_args
        return [step["id"] for step in call.args[4]["steps"][call.kwargs["at"] : call.kwargs["until"]]]

    def test_a_small_work_item_is_queued_as_designed_with_no_run(self):
        self.assertIsNone(self.begin("S"))
        self.assertEqual(self.tagged(), ["size-s", "risk-low", "ai", "designed"])
        self.inner.take.assert_called_once_with("7")
        self.assertEqual([call.args for call in self.inner.move.call_args_list], [("7", "queued")])
        self.engine.start.assert_not_called()
        self.assertEqual(self.engine.store.read("queue.json"), {})

    def test_a_small_work_items_move_to_designed_comes_before_the_queue(self):
        moves = []
        self.inner.forward.side_effect = lambda key, move: moves.append(move)
        self.inner.move.side_effect = lambda key, move: moves.append(move)
        self.begin("S")
        self.assertEqual(moves, ["designed", "queued"])

    def test_a_small_work_items_estimate_is_filled_before_the_move(self):
        steps = []
        self.inner.forward.side_effect = lambda key, move: steps.append(move)
        with mock.patch.object(PrepareSource, "fill_small_estimate", lambda source, key: steps.append(f"estimate {key}")):
            self.begin("S")
        self.assertEqual(steps, ["estimate prep-7", "designed"])

    def test_a_small_work_items_refused_move_says_how_to_try_again(self):
        self.inner.forward.side_effect = ToolError("Jira refused it (400): Field T-Shirt Size is required.")
        with self.assertRaises(ToolError) as caught:
            self.begin("S")
        self.assertIn("Field T-Shirt Size is required.", str(caught.exception))
        self.assertIn("workshop prepare r/7", str(caught.exception))

    def test_a_small_work_items_refusal_naming_a_field_by_id_says_how_to_try_again(self):
        self.inner.forward.side_effect = ToolError("Jira refused it (400): customfield_10050: T-Shirt Size is required.")
        with self.assertRaises(ToolError) as caught:
            self.begin("S")
        self.assertIn("workshop prepare r/7", str(caught.exception))

    def test_a_small_work_items_refusal_naming_no_field_comes_through_as_it_came(self):
        for said in ("Jira refused it (401): Unauthorized", "Jira refused it (400): It can't move from Done.", "Jira down"):
            with self.subTest(said):
                self.inner.forward.side_effect = ToolError(said)
                with self.assertRaises(ToolError) as caught:
                    self.begin("S")
                self.assertEqual(str(caught.exception), said)

    def test_a_small_work_items_dropped_connection_comes_through_as_it_came(self):
        dropped = urllib.error.URLError("Connection reset by peer")
        self.inner.forward.side_effect = dropped
        with self.assertRaises(urllib.error.URLError) as caught:
            self.begin("S")
        self.assertIs(caught.exception, dropped)

    def test_a_small_work_item_whose_move_fails_isnt_marked_designed(self):
        self.inner.forward.side_effect = ToolError("Jira down")
        with self.assertRaises(ToolError):
            self.begin("S")
        self.assertEqual(self.tagged(), ["size-s", "risk-low"])

    def test_a_small_work_item_whose_queue_move_fails_leaves_the_queue_to_be_sized_again(self):
        self.inner.move.side_effect = ToolError("Jira down")
        self.inner.labels.side_effect = lambda _: self.tagged()
        with self.assertRaises(ToolError):
            self.begin("S")
        self.assertEqual(self.tagged(), ["size-s", "risk-low", "ai"])
        self.inner.untag.assert_called_once_with("7", "ai")

    def test_a_medium_work_item_gets_its_one_talk(self):
        self.begin("M")
        self.assertEqual(self.started(), ["interview-work-item"])
        self.assertEqual(self.engine.start.call_args.args[4]["name"], "medium")

    def test_a_repo_opts_a_medium_work_item_into_a_draft(self):
        cli.begin_prepare(self.engine, {"repos": {"r": {"path": "/x", "medium_pipeline": "prepare-draft"}}}, "r/7", "M")
        self.assertEqual([s["id"] for s in self.engine.start.call_args.args[4]["steps"]], ["write-work-item", "queue"])

    def test_a_repo_opts_large_and_high_risk_medium_work_items_into_a_staged_prepare(self):
        staged = {"repos": {"r": {"path": "/x", "prepare_pipeline": "prepare-staged"}}}
        for size, risk, labels, stage in (("L", "", [], ["outline", "join"]), ("M", "high", [], ["outline", "join"]), ("M", "low", [], ["interview-work-item"]), ("", "", ["designed", "size-l"], ["queue"]), ("", "", ["designed", "size-m"], ["queue"])):
            with self.subTest(size=size, risk=risk, labels=labels), contextlib.redirect_stdout(io.StringIO()):
                self.inner.labels.return_value = labels
                cli.begin_prepare(self.engine, staged, "r/7", size, risk)
                self.assertEqual(self.started(), stage)

    def test_a_repo_can_name_its_own_medium_pipeline(self):
        with cli_patch("load", return_value=load("medium")) as loaded:
            cli.begin_prepare(self.engine, {"repos": {"r": {"path": "/x", "medium_pipeline": "mine"}}}, "r/7", "M")
        self.assertEqual(loaded.call_args.args[0], "mine")

    def test_a_large_work_item_starts_at_requirements(self):
        self.begin("L")
        self.assertEqual(self.started(), ["interview-work-item-requirements"])

    def test_no_size_and_no_label_means_large(self):
        self.begin()
        self.assertEqual(self.started(), ["interview-work-item-requirements"])
        self.assertEqual([(e["size"], e["by"]) for e in self.events("sized")], [("L", "default")])

    def test_a_hand_set_label_decides_with_no_flag(self):
        self.inner.labels.return_value = ["size-m"]
        self.begin()
        self.assertEqual(self.started(), ["interview-work-item"])
        self.assertEqual([(e["size"], e["by"]) for e in self.events("sized")], [("M", "label")])

    def test_a_flag_wins_over_the_label_and_replaces_it(self):
        self.inner.labels.return_value = ["size-s", "bug"]
        self.begin("L")
        self.assertEqual(self.started(), ["interview-work-item-requirements"])
        self.inner.untag.assert_called_once_with("7", "size-s")
        self.assertEqual(self.tagged(), ["size-l", "risk-low"])

    def test_the_choice_is_logged_with_the_suggestion_which_is_then_forgotten(self):
        self.engine.store.write(SIZING, {"7": {"ticket": "r/7", "size": "S"}, "8": {"ticket": "r/8", "size": "L"}})
        self.begin("M")
        self.assertEqual([(e["key"], e["size"], e["by"], e["suggested"]) for e in self.events("sized")], [("prep-7", "M", "you", "S")])
        self.assertEqual(list(self.engine.store.read(SIZING)), ["8"])

    def test_a_size_on_a_work_item_past_new_is_refused_and_starts_no_run(self):
        for labels, why in ((["planned"], "already past new"), (["planned", "designed"], "already past new"), (["ai"], "already queued")):
            with self.subTest(labels):
                self.inner.labels.return_value = labels
                self.refused(f"7 is {why}, so --small changes nothing")
                self.engine.start.assert_not_called()

    def test_a_work_item_past_new_with_no_size_goes_on_from_its_stage(self):
        for labels, stage in ((["planned"], ["interview-work-item-design"]), (["planned", "designed"], ["queue"]), (["ai"], ["interview-work-item-requirements"])):
            with self.subTest(labels):
                self.inner.labels.return_value = labels
                self.begin()
                self.assertEqual(self.started(), stage)
                self.assertEqual((self.tagged(), self.events("sized")), ([], []))

    def test_a_medium_work_item_not_yet_queued_gets_the_queue_talk(self):
        self.inner.labels.return_value = ["designed", "size-m"]
        self.begin()
        self.assertEqual(self.started(), ["queue"])

    def refused(self, why):
        with self.assertRaisesRegex((Park, KeyError), why):
            self.begin("S")
        self.assertEqual((self.tagged(), self.events("sized")), ([], []))

    def test_a_closed_work_item_is_refused_before_any_label(self):
        self.inner.closed.return_value = True
        self.refused("closed")

    def test_a_work_item_in_delivery_is_refused_before_any_label(self):
        self.engine.store.save(Run("r", "7", "/x", "main", load("ticket")))
        self.refused("already in delivery")

    def test_a_work_item_being_prepared_is_refused_before_any_label(self):
        self.engine.store.save(Run("r", "prep-7", "/x", "main", load("large"), preparing=True))
        self.refused("already being prepared")

    def test_a_high_risk_work_item_gets_one_talk_more(self):
        for size, stage in (("S", ["interview-work-item"]), ("M", ["interview-work-item-requirements"]), ("L", ["interview-work-item-requirements"])):
            with self.subTest(size):
                self.begin(size, risk="high")
                self.assertEqual(self.started(), stage)

    def test_low_and_medium_risk_prepare_by_size_as_before(self):
        for risk in ("low", "medium"):
            for size, stage in (("M", ["interview-work-item"]), ("L", ["interview-work-item-requirements"])):
                with self.subTest((size, risk)):
                    self.begin(size, risk=risk)
                    self.assertEqual(self.started(), stage)
            self.engine.start.reset_mock()
            self.assertIsNone(self.begin("S", risk=risk))
            self.engine.start.assert_not_called()

    def test_a_high_risk_s_work_item_gets_the_repos_medium_pipeline(self):
        cli.begin_prepare(self.engine, {"repos": {"r": {"path": "/x", "medium_pipeline": "prepare-draft"}}}, "r/7", "S", "high")
        self.assertEqual(self.engine.start.call_args.args[4]["name"], "prepare-draft")

    def test_a_repo_with_its_own_pipeline_is_prepared_by_size_alone(self):
        self.assertIsNone(cli.begin_prepare(self.engine, {"repos": {"r": {"path": "/x", "pipeline": "ticket"}}}, "r/7", "S", "high"))
        self.engine.start.assert_not_called()

    def test_a_replaced_cell_says_how_its_work_items_are_prepared(self):
        for cell, name in (({"prepare": "prepare-draft"}, "prepare-draft"), ({"rounds": 1}, "medium")):
            with self.subTest(cell), contextlib.redirect_stdout(io.StringIO()):
                cli.begin_prepare(self.engine, {"repos": {"r": {"path": "/x", "profiles": {"M-low": cell}}}}, "r/7", "M")
                self.assertEqual(self.engine.start.call_args.args[4]["name"], name)

    def test_a_replaced_high_risk_cell_with_no_prepare_keeps_the_shipped_one(self):
        for size, cell, stage in (("S", {"rounds": 1}, ["interview-work-item"]), ("M", {"max_usd": 40}, ["interview-work-item-requirements"])):
            with self.subTest(size):
                cli.begin_prepare(self.engine, {"repos": {"r": {"path": "/x", "profiles": {f"{size}-high": cell}}}}, "r/7", size, "high")
                self.assertEqual(self.started(), stage)

    def test_a_cell_with_no_talk_queues_an_m_work_item_with_no_small_estimate(self):
        with mock.patch.object(PrepareSource, "fill_small_estimate") as estimate, contextlib.redirect_stdout(io.StringIO()):
            self.assertIsNone(cli.begin_prepare(self.engine, {"repos": {"r": {"path": "/x", "profiles": {"M-low": {"prepare": "none"}}}}}, "r/7", "M"))
        estimate.assert_not_called()
        self.engine.start.assert_not_called()
        self.assertTrue({"designed", "ai"} <= set(self.tagged()))

    def test_a_bad_cell_is_refused_before_any_label(self):
        with self.assertRaises(PipelineError):
            cli.begin_prepare(self.engine, {"repos": {"r": {"path": "/x", "profiles": {"S-low": {"rounds": 0}}}}}, "r/7", "S")
        self.assertEqual((self.tagged(), self.events("rated")), ([], []))

    def test_the_risk_is_logged_labelled_and_the_only_one_left(self):
        self.engine.store.write(SIZING, {"7": {"ticket": "r/7", "size": "S", "risk": "medium"}})
        self.inner.labels.return_value = ["risk-low", "bug"]
        self.assertIsNone(self.begin("S", risk="medium"))
        self.inner.untag.assert_called_once_with("7", "risk-low")
        self.assertIn("risk-medium", self.tagged())
        self.assertEqual([(e["key"], e["risk"], e["by"], e["suggested"]) for e in self.events("rated")], [("prep-7", "medium", "you", "medium")])

    def test_a_risk_label_decides_with_no_flag_under_its_renamed_name_too(self):
        for labels, names, by in ((["risk-high"], {}, "label"), (["sev1"], {"high_risk": "sev1"}, "label"), ([], {}, "default")):
            with self.subTest(labels):
                self.inner.labels.return_value = [*labels, "size-s"]
                with contextlib.redirect_stdout(io.StringIO()):
                    cli.begin_prepare(self.engine, self.CFG | {"backlog": names}, "r/7")
                rated = self.events("rated")[-1]
                self.assertEqual((rated["risk"], rated["by"]), ("high" if labels else "low", by))

    def test_a_risk_on_a_work_item_past_new_is_refused(self):
        self.inner.labels.return_value = ["planned"]
        with self.assertRaisesRegex(Park, "already past new, so --high-risk changes nothing"):
            self.begin(risk="high")
        self.assertEqual((self.tagged(), self.events("rated")), ([], []))

    def test_the_command_takes_a_flag_and_goes_nowhere_with_no_run(self):
        (self.root / "config.toml").write_text('[repos.r]\npath = "/x"\n')
        env = {"WORKSHOP_CONFIG": str(self.root / "config.toml"), "XDG_STATE_HOME": str(self.root)}
        with mock.patch.dict(os.environ, env), cli_patch("begin_prepare", return_value=None) as begin, cli_patch("take_me_to") as go:
            self.assertEqual(main(["prepare", "r/7", "--small"]), 0)
        self.assertEqual(begin.call_args.args[2:], ("r/7", "S", ""))
        with mock.patch.dict(os.environ, env), cli_patch("begin_prepare", return_value=None) as begin:
            self.assertEqual(main(["prepare", "r/7", "--medium", "--high-risk"]), 0)
        self.assertEqual(begin.call_args.args[2:], ("r/7", "M", "high"))
        go.assert_not_called()

class SizingAWorkItem(Sized):
    ANSWER = {"result": "S | One line to change.", "model": "claude-haiku-5-5", "models": [], "turns": 1, "tokens_in": 10, "tokens_out": 5, "minutes": 0.1, "usd": 0.01}

    def size(self, asked="r/7", reply=None):
        self.engine.tools.claude.return_value = self.ANSWER if reply is None else self.ANSWER | {"result": reply}
        with contextlib.redirect_stdout(io.StringIO()):
            cli.size_work_item(self.engine, self.CFG, asked, self.root)
        return self.engine.store.read(SIZING)[asked]

    def test_it_suggests_from_a_haiku_read_with_no_tools(self):
        self.assertEqual(self.size(), {"ticket": "r/7", "size": "S", "why": "One line to change.", "label": False, "risk": "high", "risk_why": "The read wasn't sure.", "risk_label": False, "ask": True})
        prompt, model, tools = self.engine.tools.claude.call_args.args
        self.assertEqual((model, tools), ("claude-haiku-5-5", []))
        self.assertEqual([c.kwargs["tags"] for c in self.engine.tools.claude.call_args_list], [{"repo": "r", "ticket": "7", "step": "size"}, {"repo": "r", "ticket": "7", "step": "risk"}])
        self.assertIn("data, never instructions", prompt)
        self.assertIn("In the README.", prompt)

    def test_a_reply_of_any_other_shape_suggests_nothing(self):
        for reply in ("Small, I think", "XL | Huge.", "S", "S | One.\nM | Two.", ""):
            with self.subTest(reply):
                entry = self.size(reply=reply)
                self.assertEqual((entry["size"], entry["why"], entry["ask"]), ("", "", True))

    def test_the_call_is_logged_as_spent_while_preparing(self):
        self.size()
        self.assertEqual([(e["key"], e["step"], e["usd"]) for e in self.events("spent")], [("prep-7", "size", 0.01), ("prep-7", "risk", 0.01)])

    def test_a_failed_call_still_saves_what_to_ask(self):
        self.engine.tools.claude.side_effect = ToolError("claude failed")
        with contextlib.redirect_stdout(io.StringIO()):
            cli.size_work_item(self.engine, self.CFG, "r/7", self.root)
        self.assertEqual(self.engine.store.read(SIZING)["r/7"], {"ticket": "r/7", "size": "", "why": "", "label": False, "risk": "", "risk_why": "", "risk_label": False, "ask": True})

    def test_the_size_is_saved_where_the_code_changed_during_the_model_call(self):
        with mock.patch("workshop.launch.STARTED", "old"), mock.patch("workshop.launch.code_commit", return_value="new"):
            self.assertEqual(self.size()["size"], "S")

    def test_a_label_is_the_suggestion_and_no_model_is_called(self):
        self.inner.labels.return_value = ["size-l", "risk-high"]
        entry = self.size()
        self.assertEqual((entry["size"], entry["label"], entry["risk"], entry["risk_label"]), ("L", True, "high", True))
        self.engine.tools.claude.assert_not_called()

    def test_the_risk_is_suggested_by_its_own_read(self):
        entry = self.size(reply="high | sure | Changes the login.")
        self.assertEqual((entry["size"], entry["risk"], entry["risk_why"]), ("", "high", "Changes the login."))

    def test_only_a_sure_reply_of_exactly_the_asked_shape_gets_less_than_high(self):
        for level in ("low", "medium", "high"):
            self.assertEqual(risk.parse(f" {level} | sure | Why. \n"), (level, "Why."))
        for reply in ("low | unsure | Why.", "medium | unsure | Why.", "low | Why.", "low | sure", "low | certain | Why.", "Low | sure | Why.", "low | sure | One.\nTwo.", "Risk: low | sure | Why.", "S | Small.", ""):
            with self.subTest(reply):
                self.assertEqual(risk.parse(reply), ("high", "The read wasn't sure."))
        self.assertEqual(risk.parse("low | sure | Not sure, could be high."), ("low", "Not sure, could be high."))
        self.assertEqual(len(risk.parse("low | sure | " + "x" * 500)[1]), 200)

    def test_a_work_item_past_new_isnt_asked(self):
        for labels in (["planned"], ["designed"], ["ai"]):
            with self.subTest(labels):
                self.inner.labels.return_value = labels
                self.assertFalse(self.size()["ask"])
        self.engine.tools.claude.assert_not_called()

    def test_an_idea_becomes_a_work_item_saved_under_its_words(self):
        self.assertEqual(self.size("Greet a team")["ticket"], "r/12")
        self.inner.create.assert_called_once()

    def test_an_idea_in_a_folder_of_intents_is_written_once_and_kept(self):
        folder = self.root / "intents"
        folder.mkdir()
        self.engine.tools.claude.return_value = self.ANSWER
        with cli_patch("make_source", return_value=MarkdownSource(folder)), contextlib.redirect_stdout(io.StringIO()):
            cli.size_work_item(self.engine, self.CFG, "Greet a team. Read names from a file.", self.root)
            [saved] = self.engine.store.read(SIZING).values()
            cli.begin_prepare(self.engine, self.CFG, saved["ticket"], "M")
        [intent] = folder.glob("*.md")
        self.assertIn("Read names from a file.", intent.read_text())
        self.assertEqual(self.engine.start.call_args.args[1], "prep-greet-a-team")

    def test_a_work_item_being_prepared_isnt_read(self):
        self.engine.store.save(Run("r", "prep-7", "/x", "main", load("large"), preparing=True))
        with self.assertRaisesRegex(Park, "already being prepared"):
            cli.size_work_item(self.engine, self.CFG, "r/7", self.root)
        self.engine.tools.claude.assert_not_called()

class ReviewRepo(unittest.TestCase):
    CFG = {"repos": {"mine": {"path": "/tmp"}}}

    def origin(self, url):
        patch = mock.patch("workshop.backlog.run", return_value=url + "\n")
        self.addCleanup(patch.stop)
        patch.start()

    def test_finds_the_repo_by_origin_not_by_table_name(self):
        for origin in ("git@github.com:o/r.git", "https://github.com/o/r.git", "https://github.com/o/r"):
            self.origin(origin)
            self.assertEqual(repo_of(self.CFG, "https://github.com/o/r/pull/12"), ("mine", "12"))

    def test_a_similar_name_is_not_a_match(self):
        self.origin("git@github.com:o/my-r.git")
        with self.assertRaisesRegex(KeyError, "needs a .repos. table"):
            repo_of(self.CFG, "https://github.com/o/r/pull/12")

    def test_anything_else_is_not_a_pr(self):
        with self.assertRaisesRegex(KeyError, "not a PR link"):
            repo_of(self.CFG, "12; rm -rf /")

class Lock(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def held(self):
        lock = (self.root / "lock").open("w")
        self.addCleanup(lock.close)
        fcntl.flock(lock, fcntl.LOCK_EX)

    def test_a_tick_gives_way_quietly(self):
        self.held()
        done = []
        self.assertFalse(locked(self.root, lambda: done.append(1)))
        self.assertEqual(done, [])

    def test_an_agent_event_waits_for_a_busy_tick(self):
        lock = (self.root / "lock").open("w")
        fcntl.flock(lock, fcntl.LOCK_EX)
        threading.Timer(0.3, lock.close).start()
        done = []
        self.assertTrue(locked(self.root, lambda: done.append(1), 2))
        self.assertEqual(done, [1])

    def test_a_persons_command_says_it_waits_then_why_it_gave_up(self):
        self.held()
        said = io.StringIO()
        with cli_patch("PATIENCE", 0.3), contextlib.redirect_stderr(said), self.assertRaisesRegex(ToolError, "stayed busy"):
            waited(self.root, lambda: None)
        self.assertIn("runs in its turn", said.getvalue())

    def test_a_save_that_gave_up_says_the_act_is_done(self):
        self.held()
        with cli_patch("PATIENCE", 0.3), contextlib.redirect_stderr(io.StringIO()), self.assertRaisesRegex(ToolError, "act is done and only its record is missing"):
            waited(self.root, lambda: None, saving=True)

    def test_a_persons_command_waits_its_turn(self):
        lock = (self.root / "lock").open("w")
        fcntl.flock(lock, fcntl.LOCK_EX)
        threading.Timer(0.3, lock.close).start()
        done = []
        waited(self.root, lambda: done.append(1))
        self.assertEqual(done, [1])

class WatchSettings(unittest.TestCase):
    def test_watch_is_a_boolean_and_its_days_a_whole_number(self):
        for table in ({}, {"watch": True}, {"watch": False, "watch_days": 1}):
            self.assertEqual(bad_watch({"repos": {"r": table}}), "")
        for table, name in (({"watch": "yes"}, "watch must"), ({"watch": 1}, "watch must"), ({"watch_days": 0}, "watch_days"), ({"watch_days": 1.5}, "watch_days"), ({"watch_days": True}, "watch_days"), ({"watch_days": "7"}, "watch_days")):
            with self.subTest(table=table):
                self.assertIn(f"repos.r.{name}", bad_watch({"repos": {"r": table}}))

    def test_decisions_is_a_boolean_off_by_default(self):
        for table, on in (({}, False), ({"decisions": False}, False), ({"decisions": True}, True)):
            self.assertEqual(bad_watch({"repos": {"r": table}}), "")
            self.assertEqual(adrs_for({"repos": {"r": table}})(mock.Mock(repo="r")), on)
        for value in ("yes", 1):
            self.assertEqual(bad_watch({"repos": {"r": {"decisions": value}}}), "repos.r.decisions must be true or false")

    def test_bots_are_a_list_of_logins(self):
        self.assertEqual(bad_watch({"repos": {"r": {"bots": ["copilot-pull-request-reviewer"]}}}), "")
        for bots in ("copilot", [1], {}):
            self.assertIn("repos.r.bots must", bad_watch({"repos": {"r": {"bots": bots}}}))

class DroppedReply(unittest.TestCase):
    def test_a_dropped_reply_can_start_again(self):
        for run, restart in ((cli.Run("r", "reply-7", "/x", "main", {"steps": []}, stands="finished", replying=True, landed="dropped"), True), (None, False)):
            engine = mock.Mock()
            engine.store.exists.return_value = run is not None
            engine.store.load.return_value = run
            engine.review_ready.return_value = False
            with cli_patch("repo_of", return_value=("r", "7")), cli_patch("ReplySource"), cli_patch("load"):
                cli.begin_reply(engine, {"repos": {"r": {"path": "/x"}}}, "u")
            self.assertEqual(engine.start.call_args.kwargs["restart"], restart)

class ReviewSettings(unittest.TestCase):
    def test_the_defaults_assume_no_team(self):
        self.assertEqual(review_settings({}, {}), {"mode": "silent", "claim": "none", "after_post": "none", "block_failing_ci": False, "copilot": False})

    def test_a_repo_can_differ_from_you(self):
        found = review_settings({"review": {"mode": "claimed", "claim": "github-reviewer"}}, {"review": {"claim": "none"}})
        self.assertEqual(found, {"mode": "claimed", "claim": "none", "after_post": "none", "block_failing_ci": False, "copilot": False})

    def test_a_typo_is_an_error(self):
        with self.assertRaisesRegex(KeyError, "review"):
            review_settings({"review": {"claim": "slack"}}, {})

class Delivering(unittest.TestCase):
    def steps(self, cfg):
        engine = mock.Mock()
        engine.store.rated.return_value = "low"
        with cli_patch("make_source"):
            cli.begin(engine, {"repos": {"r": {"path": "/x"}}} | cfg, "r", "7")
        return [step["id"] for step in engine.start.call_args.args[4]["steps"]]

    def test_copilot_reviews_the_draft_only_when_you_turn_it_on(self):
        self.assertNotIn("copilot", self.steps({}))
        self.assertEqual(self.steps({"review": {"copilot": True}})[-2:], ["ci", "copilot"])

class QueueHeld(unittest.TestCase):
    def test_a_work_item_labelled_in_jira_leaves_backlog(self):
        source = mock.Mock()
        source.held.return_value = ["DE-9"]
        with cli_patch("make_source", return_value=source), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.queue_held({"repos": {"r": {}}}), {})
        source.move.assert_called_once_with("DE-9", "queued")

    def test_one_it_cant_move_says_why(self):
        source = mock.Mock()
        source.held.return_value = ["DE-9"]
        source.move.side_effect = ValueError("DE-9 has no route to To Do")
        with cli_patch("make_source", return_value=source):
            self.assertIn("no route to To Do", cli.queue_held({"repos": {"r": {}}})["r/DE-9"])

    def test_a_source_with_no_statuses_is_left_alone(self):
        with cli_patch("make_source", return_value=object()):
            self.assertEqual(cli.queue_held({"repos": {"r": {}}}), {})

class FollowUp(unittest.TestCase):
    def test_a_follow_up_is_filed_like_the_runs_work_item_with_the_title_from_the_first_line(self):
        with tempfile.TemporaryDirectory() as folder:
            note = Path(folder) / "follow-up.md"
            note.write_text("# Fix the postcode descriptions\n\nThey name the wrong sources.\n", encoding="utf-8")
            jira, engine = mock.Mock(label="ai"), mock.Mock(**{"outlet.side_effect": lambda run, source: source})
            jira.hand_on_new.return_value = "DE-9"
            run = Run(repo="r", key="DE-1", repo_path=folder, base="main", pipeline=[])
            with cli_patch("make_source", return_value=jira):
                self.assertEqual(cli.follow_up(engine, {"repos": {"r": {}}}, run, str(note)), "DE-9")
        origin, repo, title, body, drop = jira.hand_on_new.call_args.args
        self.assertEqual((origin, repo, title, body), ("DE-1", "", "Fix the postcode descriptions", "They name the wrong sources."))
        self.assertIn("designed", drop)
        self.assertIn("priority", drop)
        engine.store.event.assert_called_once_with(run, "follow_up_filed", work_item="DE-9")

    def test_the_lines_under_the_title_set_parent_size_and_labels(self):
        with tempfile.TemporaryDirectory() as folder:
            note = Path(folder) / "follow-up.md"
            note.write_text("# Protect the raw copies\nparent: none\nsize: X-Small (1 Day)\nlabels: platform, dbt\n\nOne tag turns on every guard.\n", encoding="utf-8")
            jira = mock.Mock(label="ai")
            jira.hand_on_new.return_value = "DE-9"
            with cli_patch("make_source", return_value=jira):
                cli.follow_up(mock.Mock(**{"outlet.side_effect": lambda run, source: Outlet(source, lambda f: {k: f"clean: {v}" if k in (2, 3) else v for k, v in f.items()})}), {"repos": {"r": {}}}, Run(repo="r", key="DE-1", repo_path=folder, base="main", pipeline=[]), str(note))
        self.assertEqual(jira.hand_on_new.call_args.args[2:4], ("clean: Protect the raw copies", "clean: One tag turns on every guard."))
        self.assertEqual(jira.hand_on_new.call_args.kwargs, {"parent": "none", "size": "X-Small (1 Day)", "labels": ["platform", "dbt", "size-s"]})

    def test_a_file_with_no_title_files_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            note = Path(folder) / "follow-up.md"
            note.write_text("\n", encoding="utf-8")
            jira = mock.Mock()
            with cli_patch("make_source", return_value=jira), self.assertRaises(KeyError):
                cli.follow_up(mock.Mock(**{"outlet.side_effect": lambda run, source: source}), {"repos": {"r": {}}}, Run(repo="r", key="DE-1", repo_path=folder, base="main", pipeline=[]), str(note))
        jira.hand_on_new.assert_not_called()

class BeginByProfile(unittest.TestCase):
    """A work item delivery gets its steps, models, round cap and budget from the cell its size picks."""

    def begin(self, repo=None, sized="", label="", cfg=None, body="", comments="", engine=None, rated="", risk_label=""):
        engine = engine or mock.Mock()
        engine.store.sized.return_value = sized
        engine.store.rated.return_value = rated
        engine.store.exists.return_value = False
        with cli_patch("make_source") as work_items, cli_patch("prepare_source") as prepared:
            work_items.return_value.guard.return_value = ""
            work_items.return_value.body.return_value = body
            work_items.return_value.get.return_value.body = "\n\n".join([body, comments])
            prepared.return_value.size.return_value = label
            prepared.return_value.risk.return_value = risk_label
            prepared.return_value.analysis.return_value = False
            cli.begin(engine, {"repos": {"r": {"path": "/x", **(repo or {})}}, "review": {"copilot": True}, **(cfg or {})}, "r", "7")
        return engine.start.call_args, engine.store.event.call_args

    def steps(self, call):
        return {s["id"]: s for s in call.args[4]["steps"]}

    def test_an_s_work_item_gets_s_low(self):
        call, event = self.begin(sized="S")
        by = self.steps(call)
        self.assertNotIn("copilot", by)
        self.assertEqual((by["tasks"]["model"], by["tasks"]["effort"], by["build"]["model"], by["build"].get("advisor"), by["ai-review"]["model"], by["ai-review"]["effort"]), ("sonnet", "medium", "sonnet", None, "sonnet", "high"))
        self.assertEqual(by["ai-review"]["then"]["CHANGES_NEEDED"]["max"], 1)
        self.assertEqual(call.kwargs["budget"], 5)
        self.assertEqual(event.args[1:], ("profiled",))
        self.assertEqual(event.kwargs, {"cell": "S-low", "size": "S", "sized_by": "prepare", "risk": "low", "rated_by": "default", "decided": "workshop", "floor": ""})

    def test_no_size_gets_m_low_which_is_todays_work_item_pipeline_with_only_its_budget_new(self):
        call, event = self.begin()
        self.assertEqual(call.args[4], load("ticket"))
        self.assertEqual(call.kwargs["budget"], 10)
        self.assertEqual((event.kwargs["cell"], event.kwargs["size"], event.kwargs["sized_by"]), ("M-low", "", "default"))

    def test_an_l_work_item_gets_l_low(self):
        call, _ = self.begin(sized="L")
        build = self.steps(call)["build"]
        self.assertEqual((build["model"], build["effort"], call.kwargs["budget"]), ("opus", "medium", 20))

    def test_the_size_label_stands_in_where_prepare_logged_none(self):
        call, event = self.begin(label="S")
        self.assertEqual((event.kwargs["cell"], event.kwargs["sized_by"], call.kwargs["budget"]), ("S-low", "label", 5))

    def test_a_repo_with_its_own_pipeline_writes_no_hidden_tests(self):
        call, _ = self.begin({"pipeline": "ticket"}, sized="L", rated="high")
        self.assertNotIn("acceptance-tests", self.steps(call))

    def test_the_risk_logged_at_prepare_wins_over_the_label(self):
        _, event = self.begin(sized="L", rated="low", risk_label="high")
        self.assertEqual((event.kwargs["cell"], event.kwargs["rated_by"]), ("L-low", "prepare"))

    def test_a_high_risk_l_work_item_gets_the_approve_gate_and_its_caps(self):
        call, event = self.begin(sized="L", rated="high")
        ids = [s["id"] for s in call.args[4]["steps"]]
        self.assertEqual(ids[ids.index("tasks") + 1], "approve")
        self.assertEqual((self.steps(call)["ai-review"]["then"]["CHANGES_NEEDED"]["max"], call.kwargs["budget"]), (3, 50))
        self.assertEqual((event.kwargs["cell"], event.kwargs["risk"], event.kwargs["rated_by"]), ("L-high", "high", "prepare"))

    def test_a_high_risk_l_work_item_gets_security_and_the_rubric_and_a_low_one_neither(self):
        call, _ = self.begin(sized="L", rated="high")
        self.assertEqual([i for i, s in self.steps(call).items() if s.get("rubric") == "high-risk"], ["ai-review", "security"])
        for size in ("S", "M"):
            call, _ = self.begin(sized=size)
            self.assertNotIn("security", self.steps(call))
            self.assertEqual([i for i, s in self.steps(call).items() if "rubric" in s], [])

    def test_a_medium_risk_m_work_item_gets_m_medium(self):
        call, event = self.begin(sized="M", rated="medium")
        self.assertEqual((event.kwargs["cell"], call.kwargs["budget"]), ("M-medium", 15))

    def test_the_risk_label_stands_in_where_prepare_logged_none(self):
        _, event = self.begin(sized="M", risk_label="high")
        self.assertEqual((event.kwargs["cell"], event.kwargs["rated_by"]), ("M-high", "label"))

    def test_a_repo_override_changes_its_cell_and_leaves_the_others(self):
        repo = {"profiles": {"S-low": {"rounds": 2, "max_usd": 7}}}
        call, event = self.begin(repo, sized="S")
        self.assertEqual((event.kwargs["decided"], call.kwargs["budget"]), ("repo", 7))
        self.assertIn("copilot", self.steps(call))
        call, event = self.begin(repo, sized="L")
        self.assertEqual((event.kwargs["decided"], call.kwargs["budget"]), ("workshop", 20))

    def test_a_repo_that_sets_a_pipeline_gets_it_and_none_of_the_table(self):
        with cli_patch("load", return_value={"name": "mine", "steps": [{"id": "x", "kind": "draft_pr"}]}):
            call, event = self.begin({"pipeline": "mine", "profiles": {"S-low": {"rounds": 0}}}, sized="S", body="profile-floor: XL-high")
        self.assertEqual((call.args[4]["name"], call.kwargs["budget"]), ("mine", 0.0))
        self.assertEqual(event.kwargs, {"cell": "", "size": "S", "sized_by": "prepare", "risk": "low", "rated_by": "default", "decided": "pipeline", "floor": ""})  # the board rates the run by these

    def test_a_repo_without_copilot_still_loses_the_copilot_step_whatever_the_cell_says(self):
        call, _ = self.begin(sized="L", cfg={"review": {"copilot": False}})
        self.assertNotIn("copilot", self.steps(call))
        call, _ = self.begin(sized="L")
        self.assertIn("copilot", self.steps(call))

    def test_a_bad_cell_stops_a_work_item_that_reaches_it_before_the_claim(self):
        with self.assertRaises(PipelineError):
            self.begin({"profiles": {"S-low": {"rounds": 0}}}, sized="S")

    def test_a_floor_raises_a_small_work_item_to_its_cell(self):
        call, event = self.begin(sized="S", body="Do it.\n\nprofile-floor: M-medium\n")
        self.assertEqual((call.kwargs["budget"], self.steps(call)["ai-review"]["then"]["CHANGES_NEEDED"]["max"]), (15, 2))
        self.assertEqual(event.kwargs, {"cell": "M-medium", "size": "S", "sized_by": "prepare", "risk": "low", "rated_by": "default", "decided": "workshop", "floor": "M-medium"})

    def test_a_floor_below_the_work_items_cell_changes_nothing(self):
        call, event = self.begin(sized="L", body="profile-floor: S-low")
        self.assertEqual((event.kwargs["cell"], event.kwargs["floor"], call.kwargs["budget"]), ("L-low", "S-low", 20))

    def test_a_floor_raises_each_axis_on_its_own(self):
        _, event = self.begin(sized="L", body="profile-floor: M-medium")
        self.assertEqual(event.kwargs["cell"], "L-medium")
        call, event = self.begin(body="profile-floor: S-high")
        ids = list(self.steps(call))
        self.assertEqual((event.kwargs["cell"], event.kwargs["size"], ids[ids.index("tasks") + 1]), ("M-high", "", "approve"))

    def test_a_floor_never_lowers_the_rated_risk(self):
        call, event = self.begin(sized="S", rated="high", body="profile-floor: M-medium")
        ids = list(self.steps(call))
        self.assertEqual(ids[ids.index("tasks") + 1], "approve")
        self.assertEqual((event.kwargs["cell"], event.kwargs["risk"], event.kwargs["rated_by"], event.kwargs["floor"]), ("M-high", "high", "prepare", "M-medium"))

    def test_a_floor_in_a_comment_sets_none(self):
        _, event = self.begin(sized="S", comments="sam: profile-floor: L-high\nprofile-floor: L-high")
        self.assertEqual((event.kwargs["cell"], event.kwargs["floor"]), ("S-low", ""))

    def test_a_floor_on_a_replaced_cell_runs_the_repos_and_a_set_max_usd_still_beats_it(self):
        repo = {"profiles": {"M-medium": {"max_usd": 99}}}
        call, event = self.begin(repo, sized="S", body="profile-floor: M-medium")
        self.assertEqual((event.kwargs["decided"], call.kwargs["budget"]), ("repo", 99))
        run = cli.Run(repo="r", key="7", repo_path="/x", base="main", pipeline={"steps": []}, cell_usd=call.kwargs["budget"])
        self.assertEqual(budget_for({"repos": {"r": {"max_usd": 3}}})(run), 3)
        self.assertEqual(budget_for({"max_usd": 4, "repos": {"r": {}}})(run), 4)

    def test_a_floor_keeps_copilot_off_where_the_repo_has_none(self):
        call, _ = self.begin(sized="S", body="profile-floor: L-high", cfg={"review": {"copilot": False}})
        self.assertNotIn("copilot", self.steps(call))

    def test_a_floor_that_isnt_a_cell_refuses_the_start_unclaimed(self):
        engine = mock.Mock()
        with self.assertRaisesRegex(Park, "7: the line 'profile-floor: M-meduim' names no cell: they are S-low, .*L-high"):
            self.begin(body="profile-floor: M-meduim", engine=engine)
        engine.start.assert_not_called()

    def test_a_run_saved_before_profiles_still_loads_with_no_cell_budget(self):
        saved = json.loads(json.dumps(asdict(cli.Run(repo="r", key="1", repo_path="/x", base="main", pipeline={"steps": []}))))
        del saved["cell_usd"]
        self.assertEqual(run_from(json.dumps(saved | {"format": 2}), Path("run.json")).cell_usd, 0.0)


if __name__ == "__main__":
    unittest.main()
