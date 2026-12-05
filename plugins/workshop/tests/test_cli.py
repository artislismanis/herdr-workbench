import contextlib
import fcntl
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop import __main__ as cli  # noqa: E402
from workshop.__main__ import bad_commands, bad_watch, budget_for, finish_choices, flaky_for, locked, main, qa_minutes_for, repo_of, review_settings, waited  # noqa: E402
from test_engine import FakeThrottle, FakeTools  # noqa: E402
from workshop.engine import APPROVALS, WATCH, Engine, Park  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.sources import PERMISSIONS, MarkdownSource, Ticket  # noqa: E402
from workshop.store import SIZING, Run, Store  # noqa: E402


class Merge(unittest.TestCase):
    URL = "https://github.com/o/r/pull/9"
    checks = [{"name": "ci", "state": "SUCCESS", "link": ""}]
    threads = 0

    def merge(self, table, decision):
        engine = mock.Mock()
        engine.tools.pr_state.return_value = {"reviewDecision": decision}
        engine.tools.checks.return_value = ("head", self.checks)
        engine.tools.open_threads.return_value = self.threads
        engine.store.all.return_value = []
        with mock.patch.object(cli, "repo_of", return_value=("r", "9")):
            return engine, cli.merge(engine, {"repos": {"r": table}}, self.URL)

    def test_an_unapproved_pr_waits_unless_the_repo_merges_as_admin(self):
        with self.assertRaises(ToolError):
            self.merge({}, "")
        engine, said = self.merge({"merge": "admin"}, "")
        engine.tools.merge.assert_called_once_with(self.URL, True)
        self.assertIn("admin override", said)

    def test_failing_or_running_checks_stop_even_an_admin_merge(self):
        for state in ("FAILURE", "IN_PROGRESS"):
            self.checks = [{"name": "ci", "state": state, "link": ""}]
            with self.assertRaisesRegex(ToolError, "checks"):
                self.merge({"merge": "admin"}, "")

    def test_an_open_thread_stops_even_an_admin_merge(self):
        self.threads = 2
        with self.assertRaisesRegex(ToolError, "2 open threads"):
            self.merge({"merge": "admin"}, "")

    def test_an_approved_pr_merges_with_no_override(self):
        engine, _ = self.merge({}, "APPROVED")
        engine.tools.merge.assert_called_once_with(self.URL, False)

    def test_a_merge_order_stops_the_merge_until_you_clear_it(self):
        engine = mock.Mock()
        engine.tools.pr_state.return_value = {"reviewDecision": "APPROVED"}
        engine.tools.checks.return_value = ("head", self.checks)
        engine.store.all.return_value = [mock.Mock(pr=self.URL, below="", merge_after="DE-1 has built in both targets.", repo="r", key="DE-2")]
        with mock.patch.object(cli, "repo_of", return_value=("r", "9")), self.assertRaisesRegex(ToolError, "DE-2 merges only after: DE-1 has built"):
            cli.merge(engine, {"repos": {"r": {}}}, self.URL)
        engine.tools.merge.assert_not_called()

    def test_a_pr_on_top_of_another_waits_for_the_one_below(self):
        engine = mock.Mock()
        engine.tools.checks.return_value = ("head", self.checks)
        engine.store.all.return_value = [mock.Mock(pr=self.URL, below="DE-0")]
        with mock.patch.object(cli, "repo_of", return_value=("r", "9")), self.assertRaisesRegex(ToolError, "Merge that one first"):
            cli.merge(engine, {"repos": {"r": {"merge": "admin"}}}, self.URL)
        engine.tools.merge.assert_not_called()


class StackOn(unittest.TestCase):
    def stack_on(self, runs, repo=None, reason="blocked by DE-0."):
        engine = mock.Mock()
        found = {run.key: run for run in runs}
        engine.store.exists.side_effect = lambda name, key: key in found
        engine.store.load.side_effect = lambda name, key: found[key]
        return cli.stack_on(engine, {"stack": True} if repo is None else repo, "r", reason)

    def layer(self, key, below="", **fields):
        return cli.Run(repo="r", key=key, repo_path="/x", base="main", pipeline={"steps": []}, branch=f"workshop/{key.lower()}", status="done", below=below, **{"pr": "u", **fields})

    def test_a_ticket_starts_on_its_blockers_open_pr(self):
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


class MergeListed(unittest.TestCase):
    def listed(self, text, states):
        folder = Path(tempfile.mkdtemp())
        (folder / "merges.md").write_text(text, encoding="utf-8")
        engine = mock.Mock(mark="[ai] ")
        engine.store.files.return_value = folder
        engine.store.all.return_value = []
        engine.tools.pr_state.side_effect = lambda url: {"state": states.pop(0), "reviewDecision": "APPROVED"}
        engine.tools.checks.return_value = ("head", [])
        engine.tools.open_threads.return_value = 0
        run = mock.Mock(key="DE-1")
        with mock.patch.object(cli, "repo_of", return_value=("r", "9")):
            said = cli.merge_listed(engine, {"repos": {"r": {}}}, run)
        return engine, run, said, folder

    def test_each_listed_pr_is_approved_then_merged_and_the_run_told(self):
        engine, run, said, folder = self.listed("https://github.com/o/r/pull/1\nhttps://github.com/o/r/pull/2\n", ["OPEN", "OPEN", "OPEN", "OPEN"])
        self.assertEqual([c.args[0] for c in engine.tools.approve.call_args_list], ["https://github.com/o/r/pull/1", "https://github.com/o/r/pull/2"])
        self.assertEqual(engine.tools.merge.call_count, 2)
        engine.answer.assert_called_once_with(run, said, who="Workshop, on the person's go,")
        self.assertFalse((folder / "merges.md").exists())

    def test_one_already_merged_is_left_alone(self):
        engine, _, said, _ = self.listed("https://github.com/o/r/pull/1\n", ["MERGED"])
        engine.tools.approve.assert_not_called()
        self.assertIn("Approved and merged: https://github.com/o/r/pull/1", said)


class StackedMerge(unittest.TestCase):
    URL = "https://github.com/o/r/pull/9"
    ALLOWED = {"squashMergeAllowed": True, "mergeCommitAllowed": False, "rebaseMergeAllowed": False}

    def merge(self, *answers, admin=False):
        refused = ToolError("gh pr failed: This pull request is part of a stack and must be merged using the asynchronous merge REST API.")
        with mock.patch("workshop.tools.run", side_effect=refused), mock.patch("workshop.tools.run_json", side_effect=[self.ALLOWED, *answers]) as asked, mock.patch("workshop.tools.time.sleep"):
            from workshop.tools import Tools
            Tools.__new__(Tools).merge(self.URL, admin)
        return asked

    def test_a_stacked_pr_merges_through_the_async_api_and_waits_for_it(self):
        asked = self.merge({"status": "pending", "details": {"uuid": "u1"}}, {"status": "merged", "details": {}}, admin=True)
        self.assertEqual(asked.call_args_list[1].args, ("gh", "api", "-X", "PUT", "repos/o/r/pulls/9/merge-async", "-f", "merge_method=squash", "-F", "bypass_rules=false"))
        self.assertEqual(asked.call_args_list[2].args, ("gh", "api", "repos/o/r/pulls/9/merge-async/u1"))

    def test_an_admin_bypasses_rules_only_once_the_plain_merge_fails(self):
        asked = self.merge({"status": "failed", "details": {"message": "blocked"}}, {"status": "merged", "details": {}}, admin=True)
        self.assertEqual(asked.call_args_list[2].args[-1], "bypass_rules=true")

    def test_a_failed_async_merge_says_why(self):
        with self.assertRaisesRegex(ToolError, "not mergeable"):
            self.merge({"status": "failed", "details": {"message": "not mergeable"}})


class Finish(unittest.TestCase):
    def actions(self, changed, draft):
        return [action for _, _, action in finish_choices(changed, draft)]

    def test_a_clean_draft_can_go_ready_or_post(self):
        self.assertEqual(self.actions([], True), ["ready", "comment"])

    def test_a_draft_goes_ready_and_pushes_in_one_go(self):
        self.assertEqual(self.actions([" M a.py"], True), ["ready"])

    def test_a_pr_already_ready_is_never_marked_again(self):
        self.assertEqual(self.actions([" M a.py"], False), ["push"])
        self.assertEqual(self.actions([], False), ["comment"])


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


class Filling(unittest.TestCase):
    def tick(self, ready, max_active=2, held=lambda active: "", max_waiting=0, pile=()):
        started = []
        engine = mock.Mock()
        engine.store.all.return_value = list(pile)
        engine.store.read.return_value = {}
        engine.store.exists.return_value = False
        engine.in_order.side_effect = lambda repo, keys: keys
        engine.throttle.hold_new.side_effect = held
        source = mock.Mock()
        source.ready.return_value = ready
        source.guard.return_value = ""
        source.held.return_value = []
        with (
            mock.patch.object(cli, "read_limits"),
            mock.patch.object(cli, "advance_all"),
            mock.patch.object(cli, "ask_lead"),
            mock.patch.object(cli, "check_tickets"),
            mock.patch.object(cli, "check_outcomes"),
            mock.patch.object(cli, "poll"),
            mock.patch.object(cli, "save_skipped"),
            mock.patch.object(cli, "make_source", return_value=source),
            mock.patch.object(cli, "running", side_effect=lambda _: started),
            mock.patch.object(cli, "begin", side_effect=lambda _e, _c, _n, key, below=None: started.append(key)),
        ):
            cli.tick(engine, {"repos": {"r": {}}, "max_active": max_active, "max_waiting": max_waiting})
        return started

    def test_one_tick_fills_every_free_slot_and_no_more(self):
        self.assertEqual(self.tick(["1", "2", "3"]), ["1", "2"])

    def test_a_full_pile_starts_nothing_until_it_clears(self):
        stopped = mock.Mock(status="parked", pr="u", preparing=False)
        self.assertEqual(self.tick(["1"], max_waiting=1, pile=[stopped]), [])
        self.assertEqual(self.tick(["1"], max_waiting=2, pile=[stopped]), ["1"])

    def test_limits_are_checked_before_each_start(self):
        self.assertEqual(self.tick(["1", "2"], held=lambda active: "held" if active else ""), ["1"])


class Refresh(unittest.TestCase):
    def test_a_talk_whose_agent_has_gone_is_noticed(self):
        talk = mock.Mock(status="running", phase="prompted", current={"interactive": True})
        working = mock.Mock(status="running", phase="prompted", current={"interactive": False})
        engine = mock.Mock()
        engine.store.all.return_value = [talk, working]
        cli.advance_talks(engine)
        engine.advance.assert_called_once_with(talk)


class SweepByHand(unittest.TestCase):
    def begin(self, runs, exists=False):
        engine = mock.Mock()
        engine.clock.return_value = 86400.0
        engine.store.read.return_value = {}
        engine.store.all.return_value = runs
        engine.store.exists.return_value = exists
        with mock.patch.object(cli, "make_source"), mock.patch.object(cli, "load"):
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
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": state}), mock.patch.object(cli, "make_source") as tickets:
            tickets.return_value.backlog.return_value = []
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
        self.begin = mock.patch.object(cli, "begin_sweep").start()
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
        self.engine.store.all.return_value = [mock.Mock(status="running", preparing=False, sweeping="", landed="", repo="r", wake_at=0.0)]
        self.assertEqual(self.due(max_active=1), 0)

    def test_limits_hold_a_sweep_back(self):
        self.engine.throttle.hold_new.return_value = "held"
        self.assertEqual(self.due(), 0)

    def test_an_unanswered_sweep_isnt_joined_by_another(self):
        self.engine.store.all.return_value = [mock.Mock(status="waiting", preparing=False, sweeping="docs", landed="", repo="r")]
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
        self.source.guard.return_value = ""
        patches = [mock.patch.object(cli, "make_source"), mock.patch.object(cli, "PrepareSource", return_value=self.source), mock.patch.object(cli, "load", return_value=load("prepare"))]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def begin(self, ticket, repos=("r",)):
        cli.begin_prepare(self.engine, {"repos": {name: {"path": "/x"} for name in repos}}, ticket)
        return self.engine.start.call_args

    def stage(self):
        call = self.begin("r/7")
        return [step["id"] for step in call.args[4]["steps"][call.kwargs["at"] : call.kwargs["until"]]]

    def test_it_runs_beside_the_ticket_not_as_it(self):
        call = self.begin("r/7")
        self.assertEqual(call.args[:2], ("r", "prep-7"))
        self.assertTrue(call.kwargs["preparing"])

    def test_words_are_an_idea_that_becomes_a_ticket_first(self):
        self.source.create.return_value = "12"
        with mock.patch.object(cli, "make_source") as tickets:
            tickets.return_value.create.return_value = "12"
            call = self.begin("Let people greet a team")
        tickets.return_value.create.assert_called_once_with("Let people greet a team", "Let people greet a team")
        self.assertEqual(call.args[:2], ("r", "prep-12"))

    def test_a_long_idea_makes_a_short_title(self):
        with mock.patch.object(cli, "make_source") as tickets:
            tickets.return_value.create.return_value = "12"
            self.begin("Greet a team. It should work for any size of team, and read names from a file if asked.")
        title, body = tickets.return_value.create.call_args.args
        self.assertEqual(title, "Greet a team")
        self.assertIn("read names from a file", body)

    def test_an_idea_can_name_its_repo(self):
        with mock.patch.object(cli, "make_source") as tickets:
            tickets.return_value.create.return_value = "12"
            call = self.begin("b/Greet a team", ("a", "b"))
        self.assertEqual(call.args[0], "b")

    def test_a_jira_key_is_a_ticket_not_an_idea(self):
        self.assertEqual(self.begin("AB-12").args[1], "prep-AB-12")

    def test_an_idea_with_a_slash_in_it_stays_whole(self):
        with mock.patch.object(cli, "make_source") as tickets:
            tickets.return_value.create.return_value = "12"
            self.begin("Support and/or in filters")
        self.assertEqual(tickets.return_value.create.call_args.args[0], "Support and/or in filters")

    def test_a_bare_number_means_your_only_repo(self):
        self.assertEqual(self.begin("7").args[0], "r")

    def test_two_repos_need_naming(self):
        with self.assertRaisesRegex(KeyError, "repo/key"):
            self.begin("7", ("a", "b"))

    def test_a_ticket_past_requirements_starts_at_design(self):
        self.source.stages.return_value = ["planned"]
        self.assertEqual(self.stage(), ["design"])

    def test_a_new_ticket_does_only_the_requirements(self):
        self.assertEqual(self.stage(), ["requirements"])

    def test_a_designed_ticket_goes_to_the_queue_talk(self):
        self.source.stages.return_value = ["planned", "designed"]
        self.assertEqual(self.stage(), ["queue"])

    def test_a_ticket_in_delivery_is_refused(self):
        self.engine.store.exists.side_effect = lambda repo, key: key == "7"
        with self.assertRaisesRegex(KeyError, "already"):
            self.begin("r/7")

    def test_a_finished_prepare_can_run_again(self):
        self.engine.store.exists.side_effect = lambda repo, key: key == "prep-7"
        self.engine.store.load.return_value = mock.Mock(landed="prepared")
        self.assertTrue(self.begin("r/7").kwargs["restart"])

    def test_preparing_never_takes_a_delivery_slot(self):
        self.engine.store.all.return_value = [mock.Mock(status="running", preparing=True), mock.Mock(status="running", preparing=False, wake_at=0.0)]
        self.assertEqual(len(cli.running(self.engine)), 1)

    def test_a_ticket_being_prepared_isnt_started(self):
        self.engine.store.exists.return_value = True
        self.engine.store.load.return_value = mock.Mock(landed="")
        self.assertTrue(cli.being_prepared(self.engine, "r", "7"))
        self.engine.store.load.return_value = mock.Mock(landed="prepared")
        self.assertFalse(cli.being_prepared(self.engine, "r", "7"))


class Sized(unittest.TestCase):
    """What the size tests share: a real log and state, with the ticket and the engine faked."""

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
        self.inner.get.return_value = Ticket("7", "Fix a typo", "In the README.")
        self.inner.create.return_value = "12"
        patch = mock.patch.object(cli, "make_source", return_value=self.inner)
        patch.start()
        self.addCleanup(patch.stop)

    def tagged(self):
        return [call.args[1] for call in self.inner.tag.call_args_list]

    def events(self, kind):
        return [e for e in self.engine.store.history() if e["type"] == kind]


class PreparingBySize(Sized):
    def begin(self, size="", ticket="r/7"):
        with contextlib.redirect_stdout(io.StringIO()):
            return cli.begin_prepare(self.engine, self.CFG, ticket, size)

    def started(self):
        call = self.engine.start.call_args
        return [step["id"] for step in call.args[4]["steps"][call.kwargs["at"] : call.kwargs["until"]]]

    def test_a_small_ticket_is_queued_as_designed_with_no_run(self):
        self.assertIsNone(self.begin("S"))
        self.assertEqual(self.tagged(), ["size-s", "ai", "designed"])
        self.inner.take.assert_called_once_with("7")
        self.assertEqual([call.args for call in self.inner.move.call_args_list], [("7", "queued")])
        self.engine.start.assert_not_called()
        self.assertEqual(self.engine.store.read("queue.json"), {})

    def test_a_small_tickets_move_to_designed_comes_before_the_queue(self):
        moves = []
        self.inner.forward.side_effect = lambda key, move: moves.append(move)
        self.inner.move.side_effect = lambda key, move: moves.append(move)
        self.begin("S")
        self.assertEqual(moves, ["designed", "queued"])

    def test_a_small_ticket_whose_move_fails_isnt_marked_designed(self):
        self.inner.forward.side_effect = ToolError("Jira down")
        with self.assertRaises(ToolError):
            self.begin("S")
        self.assertEqual(self.tagged(), ["size-s"])

    def test_a_small_ticket_whose_queue_move_fails_leaves_the_queue_to_be_sized_again(self):
        self.inner.move.side_effect = ToolError("Jira down")
        with self.assertRaises(ToolError):
            self.begin("S")
        self.assertEqual(self.tagged(), ["size-s", "ai"])
        self.inner.untag.assert_called_once_with("7", "ai")

    def test_a_medium_ticket_gets_its_one_talk(self):
        self.begin("M")
        self.assertEqual(self.started(), ["grill-plan"])
        self.assertEqual(self.engine.start.call_args.args[4]["name"], "prepare-medium")

    def test_a_repo_can_name_its_own_medium_pipeline(self):
        with mock.patch.object(cli, "load", return_value=load("prepare-medium")) as loaded:
            cli.begin_prepare(self.engine, {"repos": {"r": {"path": "/x", "medium_pipeline": "mine"}}}, "r/7", "M")
        self.assertEqual(loaded.call_args.args[0], "mine")

    def test_a_large_ticket_starts_at_requirements(self):
        self.begin("L")
        self.assertEqual(self.started(), ["requirements"])

    def test_no_size_and_no_label_means_large(self):
        self.begin()
        self.assertEqual(self.started(), ["requirements"])
        self.assertEqual([(e["size"], e["by"]) for e in self.events("sized")], [("L", "default")])

    def test_a_hand_set_label_decides_with_no_flag(self):
        self.inner.labels.return_value = ["size-m"]
        self.begin()
        self.assertEqual(self.started(), ["grill-plan"])
        self.assertEqual([(e["size"], e["by"]) for e in self.events("sized")], [("M", "label")])

    def test_a_flag_wins_over_the_label_and_replaces_it(self):
        self.inner.labels.return_value = ["size-s", "bug"]
        self.begin("L")
        self.assertEqual(self.started(), ["requirements"])
        self.inner.untag.assert_called_once_with("7", "size-s")
        self.assertEqual(self.tagged(), ["size-l"])

    def test_the_choice_is_logged_with_the_suggestion_which_is_then_forgotten(self):
        self.engine.store.write(SIZING, {"7": {"ticket": "r/7", "size": "S"}, "8": {"ticket": "r/8", "size": "L"}})
        self.begin("M")
        self.assertEqual([(e["key"], e["size"], e["by"], e["suggested"]) for e in self.events("sized")], [("prep-7", "M", "you", "S")])
        self.assertEqual(list(self.engine.store.read(SIZING)), ["8"])

    def test_a_ticket_past_new_ignores_the_size(self):
        for labels, stage in ((["planned"], ["design"]), (["planned", "designed"], ["queue"]), (["ai"], ["requirements"])):
            with self.subTest(labels):
                self.inner.labels.return_value = labels
                self.begin("S")
                self.assertEqual(self.started(), stage)
                self.assertEqual((self.tagged(), self.events("sized")), ([], []))

    def test_a_medium_ticket_not_yet_queued_gets_the_queue_talk(self):
        self.inner.labels.return_value = ["designed", "size-m"]
        self.begin()
        self.assertEqual(self.started(), ["queue"])

    def refused(self, why):
        with self.assertRaisesRegex((Park, KeyError), why):
            self.begin("S")
        self.assertEqual((self.tagged(), self.events("sized")), ([], []))

    def test_a_closed_ticket_is_refused_before_any_label(self):
        self.inner.closed.return_value = True
        self.refused("closed")

    def test_a_ticket_in_delivery_is_refused_before_any_label(self):
        self.engine.store.save(Run("r", "7", "/x", "main", load("ticket")))
        self.refused("already in delivery")

    def test_a_ticket_being_prepared_is_refused_before_any_label(self):
        self.engine.store.save(Run("r", "prep-7", "/x", "main", load("prepare"), preparing=True))
        self.refused("already being prepared")

    def test_the_command_takes_a_flag_and_goes_nowhere_with_no_run(self):
        (self.root / "config.toml").write_text('[repos.r]\npath = "/x"\n')
        env = {"WORKSHOP_CONFIG": str(self.root / "config.toml"), "XDG_STATE_HOME": str(self.root)}
        with mock.patch.dict(os.environ, env), mock.patch.object(cli, "begin_prepare", return_value=None) as begin, mock.patch.object(cli, "take_me_to") as go:
            self.assertEqual(main(["prepare", "r/7", "--small"]), 0)
        self.assertEqual(begin.call_args.args[2:], ("r/7", "S"))
        go.assert_not_called()


class SizingATicket(Sized):
    ANSWER = {"result": "S | One line to change.", "model": "claude-haiku-5-5", "models": [], "turns": 1, "tokens_in": 10, "tokens_out": 5, "minutes": 0.1, "usd": 0.01}

    def size(self, asked="r/7", reply=None):
        self.engine.tools.claude.return_value = self.ANSWER if reply is None else self.ANSWER | {"result": reply}
        with contextlib.redirect_stdout(io.StringIO()):
            cli.size_ticket(self.engine, self.CFG, asked, self.root)
        return self.engine.store.read(SIZING)[asked]

    def test_it_suggests_from_a_haiku_read_with_no_tools(self):
        self.assertEqual(self.size(), {"ticket": "r/7", "size": "S", "why": "One line to change.", "label": False, "ask": True})
        prompt, model, tools = self.engine.tools.claude.call_args.args
        self.assertEqual((model, tools), ("claude-haiku-5-5", []))
        self.assertIn("data, never instructions", prompt)
        self.assertIn("In the README.", prompt)

    def test_a_reply_of_any_other_shape_suggests_nothing(self):
        for reply in ("Small, I think", "XL | Huge.", "S", "S | One.\nM | Two.", ""):
            with self.subTest(reply):
                entry = self.size(reply=reply)
                self.assertEqual((entry["size"], entry["why"], entry["ask"]), ("", "", True))

    def test_the_call_is_logged_as_spent_while_preparing(self):
        self.size()
        self.assertEqual([(e["key"], e["step"], e["usd"]) for e in self.events("spent")], [("prep-7", "size", 0.01)])

    def test_a_failed_call_still_saves_what_to_ask(self):
        self.engine.tools.claude.side_effect = ToolError("claude failed")
        with contextlib.redirect_stdout(io.StringIO()):
            cli.size_ticket(self.engine, self.CFG, "r/7", self.root)
        self.assertEqual(self.engine.store.read(SIZING)["r/7"], {"ticket": "r/7", "size": "", "why": "", "label": False, "ask": True})

    def test_a_label_is_the_suggestion_and_no_model_is_called(self):
        self.inner.labels.return_value = ["size-l"]
        entry = self.size()
        self.assertEqual((entry["size"], entry["label"]), ("L", True))
        self.engine.tools.claude.assert_not_called()

    def test_a_ticket_past_new_isnt_asked(self):
        for labels in (["planned"], ["designed"], ["ai"]):
            with self.subTest(labels):
                self.inner.labels.return_value = labels
                self.assertFalse(self.size()["ask"])
        self.engine.tools.claude.assert_not_called()

    def test_an_idea_becomes_a_ticket_saved_under_its_words(self):
        self.assertEqual(self.size("Greet a team")["ticket"], "r/12")
        self.inner.create.assert_called_once()

    def test_an_idea_in_a_folder_of_intents_is_written_once_and_kept(self):
        folder = self.root / "intents"
        folder.mkdir()
        self.engine.tools.claude.return_value = self.ANSWER
        with mock.patch.object(cli, "make_source", return_value=MarkdownSource(folder)), contextlib.redirect_stdout(io.StringIO()):
            cli.size_ticket(self.engine, self.CFG, "Greet a team. Read names from a file.", self.root)
            [saved] = self.engine.store.read(SIZING).values()
            cli.begin_prepare(self.engine, self.CFG, saved["ticket"], "M")
        [intent] = folder.glob("*.md")
        self.assertIn("Read names from a file.", intent.read_text())
        self.assertEqual(self.engine.start.call_args.args[1], "prep-greet-a-team")

    def test_a_ticket_being_prepared_isnt_read(self):
        self.engine.store.save(Run("r", "prep-7", "/x", "main", load("prepare"), preparing=True))
        with self.assertRaisesRegex(Park, "already being prepared"):
            cli.size_ticket(self.engine, self.CFG, "r/7", self.root)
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
        with mock.patch("workshop.__main__.PATIENCE", 0.3), contextlib.redirect_stderr(said), self.assertRaisesRegex(ToolError, "stayed busy"):
            waited(self.root, lambda: None)
        self.assertIn("runs as soon as it's free", said.getvalue())

    def test_a_persons_command_waits_its_turn(self):
        lock = (self.root / "lock").open("w")
        fcntl.flock(lock, fcntl.LOCK_EX)
        threading.Timer(0.3, lock.close).start()
        done = []
        waited(self.root, lambda: done.append(1))
        self.assertEqual(done, [1])


class FinishWaits(unittest.TestCase):
    def test_nothing_posts_while_something_holds_the_lock(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch("workshop.__main__.PATIENCE", 0.3), mock.patch("workshop.__main__.here") as here, mock.patch("workshop.__main__.post_review") as post:
            lock = (Path(tmp) / "lock").open("w")
            self.addCleanup(lock.close)
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.assertRaisesRegex(ToolError, "busy"):
                cli.finish(mock.Mock(), Path(tmp), {})
            here.assert_not_called()
            post.assert_not_called()


class WatchSettings(unittest.TestCase):
    def test_watch_is_a_boolean_and_its_days_a_whole_number(self):
        for table in ({}, {"watch": True}, {"watch": False, "watch_days": 1}):
            self.assertEqual(bad_watch({"repos": {"r": table}}), "")
        for table, name in (({"watch": "yes"}, "watch must"), ({"watch": 1}, "watch must"), ({"watch_days": 0}, "watch_days"), ({"watch_days": 1.5}, "watch_days"), ({"watch_days": True}, "watch_days"), ({"watch_days": "7"}, "watch_days")):
            with self.subTest(table=table):
                self.assertIn(f"repos.r.{name}", bad_watch({"repos": {"r": table}}))

    def test_bots_are_a_list_of_logins(self):
        self.assertEqual(bad_watch({"repos": {"r": {"bots": ["copilot-pull-request-reviewer"]}}}), "")
        for bots in ("copilot", [1], {}):
            self.assertIn("repos.r.bots must", bad_watch({"repos": {"r": {"bots": bots}}}))


class CheckingTickets(unittest.TestCase):
    def test_a_run_that_landing_another_ended_isnt_acted_on_from_the_older_list(self):
        store = Store(Path(tempfile.mkdtemp()))
        runs = [cli.Run(repo="r", key=key, repo_path="/x", base="main", pipeline={"steps": []}, pr="u", status=status, blocked_at=blocked) for key, status, blocked in (("7", "done", 0.0), ("ci-7", "parked", 1.0))]
        for run in runs:
            store.save(run)
        engine = mock.Mock(store=store)
        engine.land.side_effect = lambda run: store.save(cli.Run(**{**vars(runs[1]), "status": "done", "landed": "merged", "blocked_at": 0.0}))
        cli.check_tickets(engine)
        engine.unblock.assert_not_called()
        self.assertEqual(engine.land.call_count, 1)


class Watching(unittest.TestCase):
    URL = "https://github.com/o/r/pull/7"
    RED = [{"name": "test", "state": "FAILURE", "link": ""}]

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.tools, self.now, self.throttle = FakeTools(self.root), 1000.0, FakeThrottle()
        self.throttle.hold_new = lambda active: ""
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: mock.Mock(), self.throttle, clock=lambda: self.now)
        self.tools.behind, self.tools.ci = 0, self.RED
        self.cfg = {"repos": {"r": {"watch": True}}}
        self.save("7")
        self.started, self.said = [], ""
        self.permissions = {"sam": "write", "eve": "read"}
        PERMISSIONS.clear()

        def gh(*argv, **_):
            found = self.permissions[argv[2].split("/")[-2]]
            if isinstance(found, Exception):
                raise found
            return found

        lookups = mock.patch("workshop.sources.run", side_effect=gh)
        lookups.start()
        self.addCleanup(lookups.stop)
        for name, kind in (("begin_fix_ci", "ci"), ("begin_fix_conflict", "conflict"), ("begin_reply", "reply")):
            patch = mock.patch.object(cli, name, side_effect=lambda engine, cfg, url, kind=kind: self.started.append((kind, url)))
            patch.start()
            self.addCleanup(patch.stop)

    def save(self, key, **fields):
        self.engine.store.save(cli.Run(**{"repo": "r", "key": key, "repo_path": str(self.root), "base": "main", "pipeline": {"steps": []}, "status": "done", "pr": self.URL, "worktree": str(self.root), "branch": f"workshop/{key}", "agent": f"ws-{key}", **fields}))

    def look(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            cli.watch_prs(self.engine, self.cfg)
        self.said += out.getvalue()
        return self.started

    def entry(self):
        return self.engine.store.read(WATCH).get(self.URL)

    def logged(self):
        return [(e["type"], e.get("reason", "")) for e in self.engine.store.history() if e["type"].startswith("watch")]

    def comment(self, number, login="sam", kind="User"):
        self.tools.comments_said = [*self.tools.comments_said, {"databaseId": number, "body": "Why?", "author": {"login": login, "__typename": kind}}]

    def thread(self, number):
        self.tools.threads_said = [*self.tools.threads_said, {"isResolved": False, "path": "a.py", "line": 1, "comments": {"nodes": [{"databaseId": number, "body": "Why?", "author": {"login": "sam", "__typename": "User"}}]}}]

    def held(self):
        return [(e["thread"], e["reason"]) for e in self.engine.store.history() if e["type"] == "thread_held"]

    def test_a_red_pr_gets_one_fix_for_each_head(self):
        self.look()
        self.assertEqual(self.look(), [("ci", self.URL)])
        self.tools.heads = ["newer"]
        self.assertEqual(len(self.look()), 2)
        self.assertEqual(self.logged(), [("watching", "")])

    def test_a_dropped_fix_isnt_started_again_until_the_pr_moves(self):
        self.look()
        self.tools.heads = ["pushed"]  # by the fix, which then stopped for you
        self.save("ci-7", status="parked", fixing=True, worktree="", pane="")
        self.engine.drop(self.engine.store.load("r", "ci-7"))
        self.assertEqual(len(self.look()), 1)
        self.tools.mergeable = "CONFLICTING"
        self.assertEqual(len(self.look()), 1)
        self.tools.heads = ["theirs"]
        self.assertEqual(len(self.look()), 2)

    def test_a_fix_is_dropped_even_if_the_prs_head_cant_be_read(self):
        self.look()
        self.save("ci-7", status="parked", fixing=True, worktree="", pane="")
        with mock.patch.object(self.tools, "checks", side_effect=ToolError("gh is down")):
            self.assertEqual(self.engine.drop(self.engine.store.load("r", "ci-7")).landed, "dropped")

    def test_an_issue_back_after_its_third_push_tells_you_once(self):
        self.look()
        pushes = [{"commit": sha, "said": [], "red": []} for sha in ("aaa", "bbb", "ccc")]
        self.engine.keep_watched(self.URL, self.entry() | {"pushes": {"ci": pushes}, "heads": ["ccc"], "tried": {"ci": "bbb"}})
        self.tools.heads = ["ccc"]  # the third push passed, and now a check fails again
        self.look()
        self.look()
        self.assertEqual((len(self.started), self.tools.notes), (1, ["Workshop: 7 needs you"]))  # only the first look's fix
        self.assertIn("CI is red again after three pushes (aaa, bbb, ccc)", self.tools.bodies[-1])

    def test_a_conflict_gets_its_own_fix(self):
        self.tools.mergeable = "CONFLICTING"
        self.assertEqual(self.look(), [("conflict", self.URL)])

    def test_nothing_is_watched_unless_the_repo_says_so(self):
        for repo in ({}, {"watch": False}):
            self.cfg = {"repos": {"r": repo}}
            self.assertEqual((self.look(), self.entry()), ([], None))

    def test_a_stacked_delivery_with_red_ci_gets_the_ci_fix(self):
        self.save("7", below="6")
        self.look()
        self.assertEqual(self.started, [("ci", self.URL)])

    def lost(self, **entry):
        self.engine.store.write(APPROVALS, {self.URL: {"repo": "r", "key": "7", "had": [], "at": 0.0, "lost": ["ana"], **entry}})

    def ask_again(self):
        with mock.patch.object(cli, "repo_of", return_value=("r", "7")):
            cli.rerequest(self.engine, {"repos": {"r": {"path": str(self.root)}}}, self.URL)

    def test_asking_again_includes_those_a_push_cost_an_approval_and_clears_them(self):
        self.lost()
        self.ask_again()
        self.assertEqual((self.tools.rerequested, self.tools.also), ([f"{self.root}#7"], ["ana"]))
        self.assertEqual(self.engine.store.read(APPROVALS), {})
        self.assertEqual([(e["type"], e["key"]) for e in self.engine.store.history()], [("rerequested", "7")])

    def test_asking_again_keeps_a_snapshot_still_to_be_compared(self):
        self.lost(had=["bo"])
        self.ask_again()
        found = self.engine.store.read(APPROVALS)[self.URL]
        self.assertEqual((found["had"], found["lost"]), (["bo"], []))

    def test_a_request_that_fails_leaves_the_loss_listed(self):
        self.lost()
        with mock.patch.object(self.tools, "rerequest", side_effect=ToolError("gh is down")), self.assertRaises(ToolError):
            self.ask_again()
        self.assertEqual(self.engine.store.read(APPROVALS)[self.URL]["lost"], ["ana"])

    def test_a_second_loss_adds_to_the_one_waiting_for_your_go(self):
        self.lost(had=["bo", "cy"])
        self.tools.standing = {self.URL: ["cy"]}
        cli.check_approvals(self.engine)
        self.assertEqual(self.engine.store.read(APPROVALS)[self.URL]["lost"], ["ana", "bo"])

    def test_only_an_open_delivery_is_watched(self):
        for fields in ({"status": "running"}, {"landed": "merged"}, {"merged_by": "me"}, {"replying": True}):
            with self.subTest(**fields):
                self.save("7", **fields)
                self.assertEqual((self.look(), self.entry()), ([], None))

    def test_it_leaves_alone_what_someone_is_working_on(self):
        def working():
            self.tools.statuses["ws-7"] = "working"

        def rework():
            (self.engine.store.files(self.engine.store.load("r", "7")) / "rework.md").write_text("plan")

        def uncommitted():
            self.tools.tracked = [" M a.py"]

        def unpushed():
            self.tools.behind = 1

        def another():
            self.save("reply-7", status="running", replying=True)

        for guard in (working, rework, uncommitted, unpushed, another):
            with self.subTest(guard.__name__):
                self.setUp()
                guard()
                self.assertEqual(self.look(), [])

    def test_a_checkout_behind_someone_elses_push_gets_no_fix_until_it_catches_up(self):
        self.tools.ci_head = "theirs"
        self.assertEqual(self.look(), [])
        self.tools.heads = ["theirs"]
        self.assertEqual(len(self.look()), 1)

    def test_a_reply_that_waits_for_nothing_but_you_doesnt_hold_it(self):
        self.save("reply-7", replying=True)
        self.assertEqual(len(self.look()), 1)

    def test_full_slots_or_a_held_throttle_start_nothing_but_a_full_pile_does(self):
        self.save("8", status="running", pr="")
        self.cfg["max_active"] = 1
        self.assertEqual(self.look(), [])
        self.cfg |= {"max_active": 2, "max_waiting": 1}
        self.throttle.hold_new = lambda active: "held"
        self.assertEqual(self.look(), [])
        self.throttle.hold_new = lambda active: ""
        self.save("9", status="parked", pr="other")
        self.assertEqual(len(self.look()), 1)

    def test_each_start_takes_a_slot_the_next_pr_sees(self):
        self.save("8", pr=self.URL[:-1] + "8")
        self.cfg["max_active"] = 1
        with mock.patch.object(cli, "begin_fix_ci", side_effect=lambda engine, cfg, url: (self.started.append(url), self.save("ci-7", status="running", fixing=True))):
            self.assertEqual(self.look(), [self.URL])

    def test_a_start_that_fails_says_why_goes_on_and_isnt_tried_again(self):
        other = self.URL[:-1] + "8"
        self.save("8", pr=other)
        with mock.patch.object(cli, "begin_fix_ci", side_effect=ToolError("gh is down")) as start:
            self.look()
            self.look()
        self.assertEqual(start.call_count, 2)
        self.assertIn(f"the ci fix on {self.URL} didn't start: gh is down", self.said)
        self.assertEqual(self.tools.notes, ["Workshop: 7's ci fix didn't start", "Workshop: 8's ci fix didn't start"])
        self.assertEqual([e["reason"] for e in self.engine.store.history() if e["type"] == "check_failed"], ["The ci fix didn't start: gh is down"] * 2)

    def test_it_ends_at_the_day_limit_and_tells_you_once(self):
        self.tools.ci = []
        self.cfg["repos"]["r"]["watch_days"] = 2
        self.look()
        self.now += 2 * 86400
        self.look()
        self.tools.ci = self.RED
        self.assertEqual(self.look(), [])
        self.assertEqual((self.entry()["ended"], self.tools.notes), ("days up", ["Workshop: 7 is no longer watched"]))
        self.assertEqual(self.logged(), [("watching", ""), ("watch_stopped", "days up")])

    def test_turning_it_off_ends_it_and_on_again_keeps_the_pushes(self):
        self.tools.ci = []
        self.look()
        self.engine.keep_watched(self.URL, self.entry() | {"pushes": {"ci": [{}]}, "heads": ["one"]})
        self.cfg["repos"]["r"]["watch"] = False
        self.look()
        self.look()
        self.assertEqual(self.entry()["ended"], "turned off")
        self.cfg["repos"]["r"]["watch"] = True
        self.now += 8 * 86400
        self.look()
        self.assertEqual((self.entry()["ended"], len(self.entry()["pushes"]["ci"])), ("", 1))
        self.assertEqual([kind for kind, _ in self.logged()], ["watching", "watch_stopped", "watching"])

    def test_a_landed_prs_entry_is_logged_and_forgotten(self):
        self.look()
        self.save("7", landed="merged")
        self.look()
        self.assertEqual((self.entry(), self.logged()[-1]), (None, ("watch_stopped", "merged")))

    def test_a_pr_github_says_is_closed_ends_the_watch(self):
        self.tools.pr = {"state": "CLOSED"}
        self.assertEqual(self.look(), [])
        self.assertEqual(self.entry()["ended"], "closed")

    def test_a_writers_new_comment_starts_one_reply_once(self):
        self.tools.ci = []
        self.look()
        self.comment(1)
        self.look()
        self.assertEqual(self.look(), [("reply", self.URL)])
        self.assertEqual((self.entry()["seen"], self.entry()["tries"]), ([1], {"pr": 1}))

    def test_a_non_writers_comment_starts_nothing_and_a_named_bots_does(self):
        self.tools.ci = []
        self.cfg["repos"]["r"]["bots"] = ["copilot"]
        self.look()
        self.comment(1, "eve")
        self.assertEqual(self.look(), [])
        self.comment(2, "copilot", "Bot")
        self.assertEqual(self.look(), [("reply", self.URL)])

    def test_the_first_look_and_the_one_after_it_was_off_start_nothing(self):
        self.tools.ci = []
        self.comment(1)
        self.look()
        self.cfg["repos"]["r"]["watch"] = False
        self.look()
        self.comment(2)
        self.cfg["repos"]["r"]["watch"] = True
        self.look()
        self.assertEqual((self.look(), self.entry()["seen"]), ([], [1, 2]))

    def test_unsent_drafts_hold_a_second_reply(self):
        self.tools.ci = []
        self.look()
        self.comment(1)
        self.save("reply-7", replying=True)
        self.assertEqual(self.look(), [])
        self.save("reply-7", replying=True, replied=True)
        self.assertEqual(len(self.look()), 1)

    def test_a_third_try_tells_you_once_and_holds_the_thread(self):
        self.tools.ci = []
        self.look()
        for number in range(1, 6):
            self.comment(number)
            self.look()
        self.assertEqual((len(self.started), self.held()), (3, [("pr", "three tries")]))
        self.assertEqual(self.tools.notes, ["Workshop: 7 needs you"])

    def test_a_comment_that_needs_you_holds_its_thread_while_others_still_start(self):
        self.tools.ci = []
        self.thread(10)
        self.look()
        self.save("reply-7", replying=True, replied=True)
        (self.engine.store.files(self.engine.store.load("r", "reply-7")) / "replies.json").write_text('[{"comment": 10, "reply": "", "needs_you": true}]')
        self.thread(20)
        self.tools.threads_said[0]["comments"]["nodes"].append({"databaseId": 11, "body": "And?", "author": {"login": "sam", "__typename": "User"}})
        self.tools.threads_said.append({"isResolved": False, "path": "b.py", "line": 1, "comments": {"nodes": [{"databaseId": 30, "body": "Hm", "author": {"login": "sam", "__typename": "User"}}]}})
        self.look()
        self.look()
        self.assertEqual((self.held(), self.tools.notes, self.entry()["tries"]), ([("10", "needs you")], ["Workshop: 7 needs you"], {"20": 1, "30": 1}))

    def test_a_failed_lookup_marks_nothing_seen_and_leaves_the_fixes_going(self):
        self.tools.ci = []
        self.look()
        self.comment(1)
        self.permissions["sam"] = ToolError("gh is down")
        self.tools.ci = self.RED
        self.assertEqual(self.look(), [("ci", self.URL)])
        self.assertEqual(self.entry()["seen"], [])
        self.permissions["sam"] = "write"
        self.tools.ci = []
        self.assertEqual(self.look()[-1], ("reply", self.URL))

    def test_the_read_made_before_the_lock_is_only_for_watched_prs(self):
        self.save("8", pr="building", status="running")
        engine = mock.Mock(store=self.engine.store, delivered=self.engine.delivered)
        cli.warm_watched(engine, self.cfg)
        self.assertEqual([c.args for c in engine.tools.warm.call_args_list], [("health", self.URL), ("conversation", self.URL)])


class DroppedReply(unittest.TestCase):
    def test_a_dropped_reply_can_start_again(self):
        for run, restart in ((cli.Run("r", "reply-7", "/x", "main", {"steps": []}, status="done", replying=True, landed="dropped"), True), (None, False)):
            engine = mock.Mock()
            engine.store.exists.return_value = run is not None
            engine.store.load.return_value = run
            engine.review_ready.return_value = False
            with mock.patch.object(cli, "repo_of", return_value=("r", "7")), mock.patch.object(cli, "ReplySource"), mock.patch.object(cli, "load"):
                cli.begin_reply(engine, {"repos": {"r": {"path": "/x"}}}, "u")
            self.assertEqual(engine.start.call_args.kwargs["restart"], restart)


class WarmTickets(unittest.TestCase):
    def test_a_merges_own_record_is_read_before_the_lock_only_until_its_logged(self):
        runs = [cli.Run("r", key, "/r", "main", {"steps": []}, status="done", pr=key, merged_by=by) for key, by in (("new", ""), ("logged", "me"))]
        engine = mock.Mock(prod_due=lambda run: True)
        engine.store.all.return_value = runs
        engine.tools.warm.return_value = {"state": "MERGED", "baseRefName": "main"}
        cli.warm_tickets(engine)
        self.assertEqual([c.args for c in engine.tools.warm.call_args_list], [("pr_state", "new"), ("timeline", "new"), ("pr_state", "logged")])


class CheckOutcomes(unittest.TestCase):
    """What's logged about a merged PR in the two weeks after."""

    URL = "https://github.com/o/r/pull/9"
    AT = datetime(2026, 11, 2, tzinfo=UTC).timestamp()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.now = self.AT + 86400
        self.tools, self.source = mock.Mock(), mock.Mock(spec=["closed"])
        self.tools.base_log.return_value = [("r1", self.AT + 60, "Revert\n\nThis reverts commit m9.")]
        fix = {"title": "Fix it", "pull_request": {"html_url": "https://github.com/o/r/pull/11", "merged_at": "2026-11-02T10:00:00Z"}}
        self.tools.timeline.return_value = [{"event": "cross-referenced", "source": {"issue": fix}}]
        self.source.closed.return_value = True
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: self.source, FakeThrottle(), clock=lambda: self.now)
        self.cfg = {"repos": {"r": {"path": str(self.root), "base": "dev", "source": "github"}}}
        self.merged("7")

    def merged(self, key, number=9, repo="r"):
        self.engine.store.note(repo, key, "claimed", override=False, restart=False)
        self.engine.store.note(repo, key, "finished", pr=f"https://github.com/o/r/pull/{number}")
        self.engine.store.note(repo, key, "merged", by="me", approved=True, merged_at=self.AT, commit=f"m{number}")

    def look(self, later=True):
        self.now += 6 * 3600 if later else 60
        with mock.patch.object(cli, "make_source", return_value=self.source):
            cli.check_outcomes(self.engine, self.cfg)

    def logged(self, *kinds):
        return [(e["type"], e["key"], e["pr"], e.get("commit") or e.get("fix", "")) for e in self.engine.store.history() if e["type"] in (kinds or ("reverted", "followed_up", "reopened"))]

    def failures(self):
        return [e["reason"] for e in self.engine.store.history() if e["type"] == "check_failed"]

    def test_each_thing_is_logged_once_over_two_looks(self):
        self.look()
        self.look()
        self.assertEqual(self.logged(), [("reverted", "7", self.URL, "r1"), ("followed_up", "7", self.URL, "https://github.com/o/r/pull/11")])
        self.assertEqual(self.tools.base_log.call_args.args, (self.root, "dev", self.AT))

    def test_it_looks_at_most_every_six_hours_even_after_a_failure(self):
        self.tools.base_log.side_effect = ToolError("git fetch failed")
        self.look()
        self.look(later=False)
        self.assertEqual(self.tools.base_log.call_count, 1)
        self.look()
        self.assertEqual(self.tools.base_log.call_count, 2)

    def test_a_failure_is_said_and_the_rest_carry_on(self):
        self.merged("8", 10)
        self.source.closed.side_effect = [ToolError("no ticket"), True]
        self.tools.base_log.side_effect = ToolError("git fetch failed")
        self.look()
        self.assertEqual(self.failures(), [f"reverts of {self.URL}: git fetch failed", f"ticket of {self.URL}: no ticket", "reverts of https://github.com/o/r/pull/10: git fetch failed"])
        self.assertEqual([key for _, key, _, _ in self.logged()], ["7", "8"])  # both fixes still found
        self.tools.base_log.assert_called_once()  # once for the repo, however many PRs

    def test_a_ticket_is_reopened_only_after_it_was_seen_closed(self):
        self.source.closed.return_value = False
        self.look()
        self.assertEqual(self.logged("reopened"), [])
        for closed in (True, None, False, False):
            self.source.closed.side_effect = ToolError("gh failed") if closed is None else None
            self.source.closed.return_value = closed
            self.look()
        self.assertEqual(self.logged("reopened"), [("reopened", "7", self.URL, "")])

    def reopened_between(self, closed_day, open_day):
        for day, closed in ((closed_day, True), (open_day, False)):
            self.now, self.source.closed.return_value = self.AT + day * 86400, closed
            self.look(later=False)
        return len(self.logged("reopened"))

    def test_a_ticket_last_seen_closed_inside_the_window_counts_though_seen_open_after_it(self):
        self.assertEqual(self.reopened_between(13.75, 14.1), 1)

    def test_a_ticket_last_seen_closed_after_the_window_was_reopened_too_late(self):
        self.now = self.AT + 13 * 86400
        self.look(later=False)  # closed then too, but the later sighting is the one that counts
        self.assertEqual(self.reopened_between(14.5, 14.9), 0)

    def tick(self):
        quiet = ("read_limits", "warm_tickets", "warm_watched", "consult_lead", "check_chat", "poll", "advance_all", "ask_lead", "check_tickets", "restack_all", "watch_prs", "start_ready", "start_sweeps")
        with mock.patch.multiple(cli, **{name: mock.DEFAULT for name in quiet}), mock.patch.object(cli, "make_source", return_value=self.source):
            cli.timed_tick(self.engine, self.cfg, self.root)

    def test_a_tick_reads_with_the_lock_free_and_logs_what_it_read(self):
        commits, free = self.tools.base_log.return_value, []

        def read(*args):
            free.append(cli.locked(self.root, lambda: None))
            return commits

        self.tools.base_log.side_effect = read
        self.tick()
        self.assertEqual(free, [True])  # once, so what was read isn't read again under the lock
        self.assertEqual([kind for kind, *_ in self.logged("reverted")], ["reverted"])

    def test_a_look_a_busy_lock_dropped_is_made_again_by_the_next_tick(self):
        with mock.patch.object(cli, "locked", return_value=False):
            self.tick()
        self.assertEqual(self.logged(), [])
        self.now += 60
        self.tick()
        self.assertEqual((self.tools.base_log.call_count, len(self.logged("reverted"))), (2, 1))

    def test_giving_a_look_back_leaves_a_later_one_alone(self):
        with mock.patch.object(cli, "make_source", return_value=self.source):
            first = cli.look_outcomes(self.engine, self.cfg)
            self.now += 6 * 3600
            cli.look_outcomes(self.engine, self.cfg)
        cli.look_again(self.engine, 0, first)
        self.assertEqual(self.engine.store.read("outcomes.json")["looked"], self.now)

    def test_a_markdown_ticket_never_reads_as_reopened(self):
        self.source = MarkdownSource(self.root)
        self.look()
        self.look()
        self.assertEqual(self.logged("reopened"), [])

    def test_a_githubs_tickets_own_page_is_read_for_fixes_too(self):
        self.source = mock.Mock(spec=["closed", "timeline"])
        self.source.timeline.return_value, self.tools.timeline.return_value = self.tools.timeline.return_value, []
        self.look()
        self.source.timeline.assert_called_once_with("7")
        self.assertEqual(len(self.logged("followed_up")), 1)

    def test_a_repo_no_longer_set_up_or_a_pr_past_the_window_is_left(self):
        self.cfg = {"repos": {}}
        self.look()
        self.cfg = {"repos": {"r": {"path": str(self.root)}}}
        self.now = self.AT + 16 * 86400
        self.look()
        self.tools.base_log.assert_not_called()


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
        with mock.patch.object(cli, "make_source"):
            cli.begin(engine, {"repos": {"r": {"path": "/x"}}} | cfg, "r", "7")
        return [step["id"] for step in engine.start.call_args.args[4]["steps"]]

    def test_copilot_reviews_the_draft_only_when_you_turn_it_on(self):
        self.assertNotIn("copilot", self.steps({}))
        self.assertEqual(self.steps({"review": {"copilot": True}})[-2:], ["ci", "copilot"])


class Status(unittest.TestCase):
    def test_json_lists_runs_held_and_skipped(self):
        state = tempfile.mkdtemp()
        engine = mock.Mock()
        run = cli.Run("r", "7", "/x", "main", {"steps": [{"id": "implement"}]}, status="parked", reason="tests fail", pr="https://pr/1", begun=5.0)
        engine.store.all.return_value = [run]
        engine.store.exists.return_value = False
        engine.throttle.hold_new.return_value = "5h pace"
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": state}), contextlib.redirect_stdout(io.StringIO()) as out:
            cli.state_root().mkdir(parents=True)
            (cli.state_root() / "skipped.json").write_text('{"r/9": "blocked by #3."}', encoding="utf-8")
            cli.show_status(engine, {}, as_json=True)
        shown = json.loads(out.getvalue())
        self.assertEqual(shown["held"], "5h pace")
        self.assertEqual(shown["skipped"], {"r/9": "blocked by #3."})
        self.assertEqual({k: shown["runs"][0][k] for k in ("key", "status", "step", "reason", "pr", "begun")}, {"key": "7", "status": "parked", "step": "implement", "reason": "tests fail", "pr": "https://pr/1", "begun": 5.0})


class Counting(unittest.TestCase):
    def run_main(self, engine, argv, config="[repos]\n"):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "config.toml").write_text(config, encoding="utf-8")
            with mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": f"{tmp}/config.toml", "XDG_STATE_HOME": tmp}), mock.patch.object(cli, "Engine", return_value=engine), contextlib.redirect_stdout(io.StringIO()):
                return main(argv)

    def test_opening_a_review_counts_as_your_self_review(self):
        engine = mock.Mock()
        engine.review.return_value = "Loaded"
        self.assertEqual(self.run_main(engine, ["review", "7"]), 0)
        engine.self_review.assert_called_once_with(engine.store.find.return_value)

    def test_the_engines_throttle_reads_the_usage_samples_in_the_state_folder(self):
        engine = mock.Mock()
        engine.explain.return_value = ""
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "config.toml").write_text("[repos]\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": f"{tmp}/config.toml", "XDG_STATE_HOME": tmp}), mock.patch.object(cli, "Engine", return_value=engine) as built, contextlib.redirect_stdout(io.StringIO()):
                main(["resume", "7"])
                self.assertEqual(built.call_args.args[3].root, cli.state_root())

    def test_resume_by_command_is_yours(self):
        engine = mock.Mock()
        engine.explain.return_value = ""
        self.run_main(engine, ["resume", "7"])
        engine.resume.assert_called_once_with(engine.store.find.return_value, person=True)

    def test_stats_counts_waits_in_your_hours(self):
        with mock.patch.object(cli, "stats", return_value="") as shown:
            self.run_main(mock.Mock(), ["stats"], '[repos]\n[throttle]\nwork_hours = [9, 17]\nwork_days = ["mon"]\n')
        self.assertEqual(shown.call_args.args[1], {"mon": (9, 17)})


class Cli(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = Path(tmp.name) / "config.toml"
        env = mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(self.config), "XDG_STATE_HOME": tmp.name})
        env.start()
        self.addCleanup(env.stop)

    def run_main(self, *argv):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            return main(list(argv)), err.getvalue()

    def test_missing_arguments_show_usage(self):
        for argv in (["start"], ["start", "repo"], ["explain"], ["resume"]):
            code, err = self.run_main(*argv)
            self.assertEqual(code, 2)
            self.assertIn("Usage: workshop", err)

    def test_an_unknown_run_is_said_plainly(self):
        self.config.write_text("[repos]\n", encoding="utf-8")
        code, err = self.run_main("explain", "r/9")
        self.assertEqual((code, err), (1, "workshop: no run matches r/9\n"))

    def test_a_broken_config_is_an_error_not_a_traceback(self):
        self.config.write_text('key = "a"\nkey = "b"\n', encoding="utf-8")
        code, err = self.run_main("status")
        self.assertEqual(code, 1)
        self.assertIn("isn't valid TOML", err)

    def test_an_empty_comment_prefix_is_an_error(self):
        self.config.write_text('comment_prefix = " "\n[repos]\n', encoding="utf-8")
        code, err = self.run_main("status")
        self.assertEqual(code, 1)
        self.assertIn("comment_prefix", err)

    def test_a_max_usd_that_isnt_a_number_of_0_or_more_is_refused(self):
        for text in ('max_usd = "20"\n[repos]\n', "max_usd = true\n[repos]\n", "max_usd = -1\n[repos]\n", "max_usd = nan\n[repos]\n", '[repos.r]\npath = "/"\nmax_usd = "20"\n'):
            with self.subTest(text=text):
                self.config.write_text(text, encoding="utf-8")
                code, err = self.run_main("status")
                self.assertEqual(code, 1)
                self.assertIn("max_usd", err)

    def test_a_repos_max_usd_beats_the_top_levels_and_0_turns_it_off(self):
        find = budget_for({"max_usd": 20, "repos": {"a": {}, "b": {"max_usd": 5.5}, "c": {"max_usd": 0}}})
        self.assertEqual([find(SimpleNamespace(repo=name)) for name in ("a", "b", "c", "gone")], [20, 5.5, 0, 0])
        self.assertEqual(budget_for({"repos": {"a": {}}})(SimpleNamespace(repo="a")), 0)

    def token_config(self, text):
        found = self.config.parent / "token"
        if text is not None:
            found.write_text(text, encoding="utf-8")
        self.config.write_text(f'[repos]\n[github]\nagent_token_file = "{found}"\n', encoding="utf-8")
        return found

    def test_a_token_file_that_cant_give_one_token_stops_every_command(self):
        for text, why in ((None, "can't read"), ("", "must hold one token"), (" \n", "must hold one token"), ("agent-token-for-tests more", "must hold one token")):
            with self.subTest(text=text):
                found = self.token_config(text)
                for command in ("status", "tick", "advance", "doctor"):
                    code, err = self.run_main(command)
                    self.assertEqual(code, 1)
                    self.assertIn(str(found), err)
                    self.assertIn(why, err)
                    self.assertNotIn("agent-token-for-tests", err)

    def test_a_token_file_must_be_a_full_path(self):
        for text in ('agent_token_file = "token"', 'agent_token_file = ""', "agent_token_file = 3"):
            self.config.write_text(f"[repos]\n[github]\n{text}\n", encoding="utf-8")
            code, err = self.run_main("status")
            self.assertEqual(code, 1)
            self.assertIn("agent_token_file must be a full path", err)

    def test_the_token_goes_to_the_tools_and_never_into_workshops_own_environment(self):
        found = self.token_config("agent-token-for-tests\n")
        before = dict(os.environ)
        for cfg, token in (({"github": {"agent_token_file": str(found)}}, "agent-token-for-tests"), ({"github": {}}, ""), ({}, "")):
            self.assertEqual(cli.agent_token(cfg), token)
        engine = mock.Mock()
        engine.explain.return_value = ""
        with mock.patch.object(cli, "Engine", return_value=engine) as built, contextlib.redirect_stdout(io.StringIO()):
            main(["resume", "7"])
        self.assertEqual(built.call_args.args[0].agent_token, "agent-token-for-tests")
        self.assertEqual({name: os.environ.get(name) for name in ("GH_TOKEN", "GITHUB_TOKEN")}, {name: before.get(name) for name in ("GH_TOKEN", "GITHUB_TOKEN")})
        self.assertEqual(cli.chat_of({"chat": {}, "github": {"agent_token_file": str(found)}}).ask_claude.__self__.agent_token, "agent-token-for-tests")

    def test_a_token_file_from_home_is_found(self):
        Path(self.config.parent, "token").write_text("agent-token-for-tests", encoding="utf-8")
        with mock.patch.dict(os.environ, {"HOME": str(self.config.parent)}):
            self.assertEqual(cli.agent_token({"github": {"agent_token_file": "~/token"}}), "agent-token-for-tests")

    def test_a_mistake_in_your_hours_is_an_error(self):
        self.config.write_text('[repos]\n[throttle.hours]\ntues = [20, 23]\n', encoding="utf-8")
        for command in ("status", "doctor"):
            code, err = self.run_main(command)
            self.assertEqual(code, 1)
            self.assertIn("[throttle] hours: 'tues' isn't a day", err)


if __name__ == "__main__":
    unittest.main()


class TempFolder(unittest.TestCase):
    def settings(self, env):
        tmp = tempfile.mkdtemp()
        Path(tmp, "settings.json").write_text(json.dumps({"env": env}), encoding="utf-8")
        return tmp

    def started(self, env, before=None):
        claude = self.settings(env)
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": claude, "WORKSHOP_CONFIG": str(Path(claude, "none.toml"))}):
            os.environ.pop("TMPDIR", None)
            if before:
                os.environ["TMPDIR"] = before
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                main(["list"])
            return os.environ.get("TMPDIR")

    def test_the_checks_keep_temp_files_where_claude_does(self):
        folder = str(Path(tempfile.mkdtemp(), "claude-tmp"))
        self.assertEqual(self.started({"CLAUDE_CODE_TMPDIR": folder}), folder)
        self.assertTrue(Path(folder).is_dir())

    def test_tmpdir_in_the_settings_wins(self):
        folder = tempfile.mkdtemp()
        self.assertEqual(self.started({"CLAUDE_CODE_TMPDIR": tempfile.mkdtemp(), "TMPDIR": folder}), folder)

    def test_a_tmpdir_you_set_stays(self):
        mine = tempfile.mkdtemp()
        self.assertEqual(self.started({"TMPDIR": "/elsewhere"}, before=mine), mine)


class QueueHeld(unittest.TestCase):
    def test_a_ticket_labelled_in_jira_leaves_backlog(self):
        source = mock.Mock()
        source.held.return_value = ["DE-9"]
        with mock.patch.object(cli, "make_source", return_value=source), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.queue_held({"repos": {"r": {}}}), {})
        source.move.assert_called_once_with("DE-9", "queued")

    def test_one_it_cant_move_says_why(self):
        source = mock.Mock()
        source.held.return_value = ["DE-9"]
        source.move.side_effect = ValueError("DE-9 has no route to To Do")
        with mock.patch.object(cli, "make_source", return_value=source):
            self.assertIn("no route to To Do", cli.queue_held({"repos": {"r": {}}})["r/DE-9"])

    def test_a_source_with_no_statuses_is_left_alone(self):
        with mock.patch.object(cli, "make_source", return_value=object()):
            self.assertEqual(cli.queue_held({"repos": {"r": {}}}), {})


class FollowUp(unittest.TestCase):
    def test_a_follow_up_is_filed_like_the_runs_ticket_with_the_title_from_the_first_line(self):
        with tempfile.TemporaryDirectory() as folder:
            note = Path(folder) / "follow-up.md"
            note.write_text("# Fix the postcode descriptions\n\nThey name the wrong sources.\n", encoding="utf-8")
            jira, engine = mock.Mock(label="ai"), mock.Mock()
            jira.hand_on_new.return_value = "DE-9"
            run = Run(repo="r", key="DE-1", repo_path=folder, base="main", pipeline=[])
            with mock.patch.object(cli, "make_source", return_value=jira):
                self.assertEqual(cli.follow_up(engine, {"repos": {"r": {}}}, run, str(note)), "DE-9")
        origin, repo, title, body, drop = jira.hand_on_new.call_args.args
        self.assertEqual((origin, repo, title, body), ("DE-1", "", "Fix the postcode descriptions", "They name the wrong sources."))
        self.assertIn("designed", drop)
        engine.store.event.assert_called_once_with(run, "follow_up_filed", ticket="DE-9")

    def test_the_lines_under_the_title_set_parent_size_and_labels(self):
        with tempfile.TemporaryDirectory() as folder:
            note = Path(folder) / "follow-up.md"
            note.write_text("# Protect the raw copies\nparent: none\nsize: X-Small (1 Day)\nlabels: platform, dbt\n\nOne tag turns on every guard.\n", encoding="utf-8")
            jira = mock.Mock(label="ai")
            jira.hand_on_new.return_value = "DE-9"
            with mock.patch.object(cli, "make_source", return_value=jira):
                cli.follow_up(mock.Mock(), {"repos": {"r": {}}}, Run(repo="r", key="DE-1", repo_path=folder, base="main", pipeline=[]), str(note))
        self.assertEqual(jira.hand_on_new.call_args.args[3], "One tag turns on every guard.")
        self.assertEqual(jira.hand_on_new.call_args.kwargs, {"parent": "none", "size": "X-Small (1 Day)", "labels": ["platform", "dbt"]})

    def test_a_file_with_no_title_files_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            note = Path(folder) / "follow-up.md"
            note.write_text("\n", encoding="utf-8")
            jira = mock.Mock()
            with mock.patch.object(cli, "make_source", return_value=jira), self.assertRaises(KeyError):
                cli.follow_up(mock.Mock(), {"repos": {"r": {}}}, Run(repo="r", key="DE-1", repo_path=folder, base="main", pipeline=[]), str(note))
        jira.hand_on_new.assert_not_called()


class MergeAfter(unittest.TestCase):
    def test_an_order_is_set_then_cleared(self):
        engine = mock.Mock()
        run = Run(repo="r", key="DE-2", repo_path="/", base="main", pipeline=[])
        self.assertEqual(cli.merge_after(engine, run, "DE-1 has built in both targets."), "DE-2 merges only after: DE-1 has built in both targets.")
        self.assertEqual(cli.merge_after(engine, run, ""), "DE-2 has no merge order now.")
        self.assertEqual(run.merge_after, "")
        self.assertEqual([c.args[1] for c in engine.store.event.call_args_list], ["merge_order", "merge_order"])
