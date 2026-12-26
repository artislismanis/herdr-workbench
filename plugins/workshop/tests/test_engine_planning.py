import isolation  # noqa: F401
import json
import os
import re
import shutil
import sys
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_learn import DAY, FINDING, a_run, failed_rounds, found, log, put  # noqa: E402
from workshop import lead, learn, workstreams  # noqa: E402
from workshop.engine import PREFIX, STEP_TIMEOUT, Engine, Park  # noqa: E402
from workshop.without_me import off_list  # noqa: E402
from workshop.engine_base import blocked_by, check_overlap, estimating, owned_files, part, size_named  # noqa: E402
from workshop.launch import size_of  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.sources import Item, MarkdownSource, PrepareSource, SweepSource, WorkItem  # noqa: E402
from workshop.store import Run, Store  # noqa: E402
from fakes import Case, FakeThrottle, FakeWorkItems, FakeTools, acted, to_draft  # noqa: E402


class Sweeps(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.tools, self.work_item = FakeTools(self.root), mock.Mock()
        self.work_item.backlog.return_value = [Item("1", "Old", [], False), Item("2", "Stale", [], False), Item("3", "Queued", ["ai"], True)]
        self.work_item.create.return_value = "9"
        self.source = SweepSource(self.work_item, "docs", [])
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: self.source, FakeThrottle(), clock=lambda: 1000.0)

    def start(self):
        return self.engine.start("r", "sweep-docs-1", self.root, "main", load("sweep-docs"), self.source, sweeping="docs")

    def swept(self, proposals):
        run = self.start()
        files = self.engine.store.files(run)
        (files / "sweep.md").write_text("Looked around.\n\nVERDICT: DONE\n")
        (files / "proposals.json").write_text(json.dumps(proposals))
        self.tools.statuses[run.step_agent] = "idle"
        return self.engine.advance(run)

    CREATE = {"action": "create", "title": "Add docs", "body": "Body", "size": "S", "risk": "low", "why": "Missing"}
    CLOSE = {"action": "close", "key": "1", "why": "Done already"}
    COMMENT = {"action": "comment", "key": "2", "text": "Which one?", "why": "Vague"}

    def test_a_long_key_still_makes_a_name_herdr_takes(self):
        run = self.engine.start("r", "sweep-backlog-20261101", self.root, "main", load("sweep-backlog"), self.source, sweeping="backlog")
        self.assertLessEqual(len(run.step_agent), 32)
        self.assertTrue(run.step_agent.endswith("-sweep-1"))

    def test_the_prompt_says_how_to_propose(self):
        self.start()
        self.assertIn("proposals.json", self.tools.prompts[-1][1])

    def test_each_answer_to_a_proposal_counts(self):
        run = self.swept([self.CREATE, self.CLOSE])
        run = self.engine.approve(run)
        self.engine.reject(run, "n")
        self.assertEqual(acted(self.engine), [("approve", "decide"), ("reject", "decide")])

    def test_nothing_changes_before_your_go(self):
        run = self.swept([self.CREATE, self.CLOSE])
        self.assertEqual((run.stands, run.current["id"]), ("wait", "decide"))
        self.work_item.create.assert_not_called()

    def test_its_checkout_goes_once_its_agent_is_done(self):
        run = self.swept([self.CLOSE])
        self.assertEqual((run.worktree, run.pane, len(self.tools.removed)), ("", "", 1))
        self.assertEqual(self.engine.approve(run).landed, "swept")
        self.assertEqual((len(self.tools.removed), self.tools.worktrees), (1, 1))

    def test_guidance_brings_a_checkout_back_for_the_agent(self):
        run = self.engine.reject(self.swept([self.CLOSE]), "Comment instead")
        self.assertEqual((run.current["id"], self.tools.worktrees), ("sweep", 2))

    def test_the_answer_says_what_it_does(self):
        run = self.swept([self.CLOSE])
        self.assertEqual(self.engine.choices(run)[0][0][0], "Close it")

    def test_it_asks_about_one_at_a_time(self):
        run = self.swept([self.CLOSE, self.CREATE])
        self.assertEqual(run.reason, "1 of 2: Close 1, Old?")
        self.assertEqual(self.engine.proposal(run), "Why: Done already")
        self.work_item.close.assert_not_called()

    def test_nothing_happens_until_every_answer_is_in(self):
        run = self.engine.approve(self.swept([self.CLOSE, self.COMMENT]))
        self.work_item.close.assert_not_called()
        self.assertEqual((run.stands, run.reason), ("wait", "2 of 2: Comment on 2, Stale?"))
        run = self.engine.approve(run)
        self.work_item.close.assert_called_once_with("1", f"{PREFIX} Done already")
        self.work_item.report.assert_called_once_with("2", f"{PREFIX} Which one?")
        self.assertEqual(run.landed, "swept")

    def test_the_last_go_ends_it(self):
        run = self.engine.approve(self.swept([self.CREATE]))
        self.assertEqual((run.stands, run.landed), ("finished", "swept"))
        self.assertIn("docs sweep", self.work_item.create.call_args.args[1])
        self.assertEqual(self.work_item.create.call_args.kwargs["labels"], ["size-s", "risk-low"])

    def test_nothing_to_propose_ends_quietly(self):
        run = self.swept([])
        self.assertEqual((run.stands, run.landed, run.label), ("finished", "swept", "swept"))
        self.assertEqual(len(self.tools.removed), 1)

    def test_dropping_one_takes_its_checkout(self):
        run = self.engine.drop(self.swept([self.CREATE]), "Not now")
        self.assertEqual((run.landed, len(self.tools.removed)), ("dropped", 1))

    def test_a_drop_needs_no_pane_once_the_checkout_has_gone(self):
        run = self.start()
        for _ in range(2):
            self.tools.statuses[run.step_agent] = "gone"
            run = self.engine.advance(run)
        self.tools.lost = {run.pane}
        shutil.rmtree(run.worktree)
        with mock.patch.object(self.tools, "linked", side_effect=ToolError("herdr worktree failed: worktree path not found")):
            run = self.engine.drop(run, "Again")
        self.assertEqual((run.stands, run.landed, run.worktree), ("finished", "dropped", ""))
        self.work_item.create.assert_not_called()

    def test_a_broken_file_is_a_stop_not_a_quiet_nothing(self):
        run = self.start()
        files = self.engine.store.files(run)
        (files / "sweep.md").write_text("VERDICT: DONE\n")
        (files / "proposals.json").write_text("{half")
        self.tools.statuses[run.step_agent] = "idle"
        self.assertEqual(self.engine.advance(run).stands, "stop")

    def test_a_sweep_never_queues_anything(self):
        self.engine.approve(self.swept([{**self.CREATE, "labels": ["ai"]}]))
        self.assertEqual(len(self.work_item.create.call_args.args), 2)
        self.work_item.tag.assert_not_called()

    def test_n_skips_it_and_asks_the_next(self):
        run = self.engine.reject(self.swept([self.CREATE, self.CLOSE]), "n")
        self.assertEqual(run.reason, "2 of 2: Close 1, Old?")
        self.engine.approve(run)
        self.work_item.create.assert_not_called()
        self.work_item.close.assert_called_once()

    def test_skipped_proposals_are_remembered(self):
        self.engine.reject(self.swept([self.CREATE]), "n")
        self.assertEqual(self.engine.store.read("sweeps.json")["r/docs"]["declined"], ["Add docs"])

    def test_skipping_the_last_ends_it(self):
        self.assertEqual(self.engine.reject(self.swept([self.CREATE]), "N").landed, "swept")

    def guided(self):
        run = self.engine.reject(self.swept([self.CLOSE, self.COMMENT]), "Keep it open and comment instead")
        return self.engine.approve(run)

    def agent_rewrites(self, run, proposals):
        files = self.engine.store.files(run)
        (files / "sweep.md").write_text("Revised.\n\nVERDICT: DONE\n")
        (files / "proposals.json").write_text(json.dumps(proposals))
        self.tools.statuses[run.step_agent] = "idle"
        return self.engine.advance(run)

    def test_guidance_of_the_principal_never_reads_as_the_owners(self):
        self.engine.principal = True
        run = self.engine.approve(self.engine.reject(self.swept([self.CLOSE, self.COMMENT]), "Keep it open"))
        self.assertIn("Proposal 1: This is from the Principal, an agent.", (self.engine.store.files(run) / "feedback.md").read_text())
        sent = self.tools.prompts[-1][1]
        self.assertIn("## Entries from the Principal", sent)
        self.assertNotIn("comes from the repo's owner", sent)

    def test_guidance_waits_for_every_answer_then_goes_to_the_agent(self):
        run = self.engine.reject(self.swept([self.CLOSE, self.COMMENT]), "Keep it open")
        self.assertEqual((run.stands, run.reason), ("wait", "2 of 2: Comment on 2, Stale?"))
        run = self.engine.approve(run)
        self.assertEqual((run.stands, run.current["id"]), ("working", "sweep"))
        self.assertIn("Proposal 1: Keep it open", (self.engine.store.files(run) / "feedback.md").read_text())
        self.assertIn("answered them", self.tools.prompts[-1][1])
        self.assertNotIn("five at most", self.tools.prompts[-1][1])
        self.work_item.close.assert_not_called()

    def test_guidance_is_recorded_as_the_decide_gate_ending_and_sending_it_back_to_the_agent(self):
        run = self.guided()
        self.assertEqual(run.last, ["decide", "guided"])
        self.assertIn("decide", run.ran)
        self.assertEqual(run.reworking, ["decide", "sweep", ""])

    def test_a_settled_decision_is_recorded_as_the_decide_gate_ending(self):
        run = self.engine.approve(self.swept([self.CLOSE]))
        self.assertEqual(run.last, ["decide", "settled"])
        self.assertIn("decide", run.ran)
        self.assertEqual(run.reworking, [])

    def test_what_the_agent_does_with_guidance_goes_ahead_without_asking_again(self):
        run = self.agent_rewrites(self.guided(), [{"action": "comment", "key": "1", "text": "Duplicate of 2", "why": "Asked"}, self.COMMENT])
        self.assertEqual((run.stands, run.landed), ("finished", "swept"))
        self.work_item.close.assert_not_called()
        self.assertEqual([c.args for c in self.work_item.report.call_args_list], [("1", f"{PREFIX} Duplicate of 2"), ("2", f"{PREFIX} Which one?")])

    def test_the_agent_can_drop_one_on_your_guidance(self):
        run = self.agent_rewrites(self.guided(), [{"action": "skip"}, self.COMMENT])
        self.assertEqual(run.landed, "swept")
        self.work_item.close.assert_not_called()

    def test_a_real_question_from_the_agent_comes_back_to_you(self):
        run = self.guided()
        (self.engine.store.files(run) / "ask.md").write_text("Ask: Which work item do you mean?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n")
        self.tools.statuses[run.step_agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(run.stands, "wait")
        self.assertIn("Which work item", run.reason)
        self.work_item.close.assert_not_called()

    def test_a_question_after_a_refused_command_says_a_yes_wont_lift_it(self):
        run = self.guided()
        run.worktree = str(self.tools.work)
        (self.engine.store.files(run) / "ask.md").write_text("Ask: Can I run git restore?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n")
        self.tools.denials, self.tools.denied_text = [("a", "Bash", "bash_rule")], {"a": "git restore a.png"}
        self.tools.statuses[run.step_agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(run.stands, "wait")
        self.assertIn("a yes won't lift that:\n- a Bash command, denied by a deny rule on a Bash command", run.reason)
        self.assertEqual(lead.question(run), "")
        self.assertEqual([e["commands"] for e in self.engine.store.history() if e["type"] == "refused"], [["a Bash command, denied by a deny rule on a Bash command"]])

    def test_a_refusal_before_a_card_goes_back_still_shows_at_the_wait(self):
        run = self.guided()
        run.worktree = str(self.tools.work)
        ask = self.engine.store.files(run) / "ask.md"
        ask.write_text("Ask: Can I run git restore?\nWhy now: " + "word " * 30 + "\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n")
        self.tools.denials, self.tools.denied_text = [("a", "Bash", "bash_rule")], {"a": "git restore a.png"}
        self.tools.statuses[run.step_agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(run.stands, "working")
        self.tools.denials = []
        self.tools.statuses[run.step_agent] = "idle"
        ask.write_text("Ask: Can I run git restore?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n")
        run = self.engine.advance(run)
        self.assertEqual(run.stands, "wait")
        self.assertIn("a yes won't lift that:\n- a Bash command, denied by a deny rule on a Bash command", run.reason)

    def test_a_proposal_with_a_field_missing_stops_before_anything_is_done(self):
        run = self.agent_rewrites(self.guided(), [self.CLOSE, {"action": "comment", "key": "2", "why": "No text"}])
        self.assertEqual(run.stands, "stop")
        self.assertIn("proposal 2 has no text", run.reason)
        self.work_item.close.assert_not_called()

    def test_a_new_work_item_with_no_real_risk_stops_before_anything_is_done(self):
        run = self.agent_rewrites(self.guided(), [self.CLOSE, {**self.CREATE, "risk": "tiny"}])
        self.assertIn("proposal 2's size isn't S, M or L, or its risk", run.reason)
        self.work_item.close.assert_not_called()

    def test_retrying_a_broken_file_asks_the_agent_again(self):
        run = self.agent_rewrites(self.guided(), [{"action": "comment", "key": "2", "why": "No text"}])
        run = self.engine.retry(run)
        self.assertEqual((run.stands, run.current["id"]), ("working", "sweep"))
        self.assertIn("answered them", self.tools.prompts[-1][1])

    def test_a_work_item_out_of_reach_isnt_touched(self):
        queued = {**self.CLOSE, "key": "3"}
        run = self.engine.approve(self.swept([queued, {**self.COMMENT, "key": "77"}]))
        run = self.engine.approve(run)
        self.work_item.close.assert_not_called()
        self.work_item.report.assert_not_called()
        self.assertEqual(run.left_alone, ["Close 3, Queued: it's queued.", "Comment on 77: it's no longer open, or it's claimed."])

    def test_a_work_item_with_a_run_isnt_touched(self):
        run = self.swept([self.CLOSE])
        self.engine.store.save(replace(run, key="1"))
        run = self.engine.approve(run)
        self.work_item.close.assert_not_called()
        self.assertEqual(run.left_alone, ["Close 1, Old: it has a run, held."])

    def work_item_run(self, status, landed=""):
        self.engine.store.save(Run(repo="r", key="1", repo_path="/", base="main", pipeline={"name": "x", "steps": []}, stands=status, landed=landed))

    def left_notices(self):
        return [title for title in self.tools.notes if "alone" in title]

    def test_a_running_work_item_is_left_alone_and_says_so(self):
        run = self.swept([self.CLOSE])
        self.work_item.backlog.return_value = []  # it's claimed while it runs
        self.work_item_run("working")
        run = self.engine.approve(run)
        self.work_item.close.assert_not_called()
        line = "Close 1, Old: it has a run, working."
        self.assertEqual((run.landed, run.left_alone), ("swept", [line]))
        self.assertEqual([e["why"] for e in self.engine.store.events(run) if e["type"] == "left_alone"], ["it has a run, working"])
        self.assertEqual(self.left_notices(), ["Workshop: sweep-docs-1 left 1 alone"])
        self.assertIn(f"Left alone: {line}", self.engine.explain(run))

    def test_a_dropped_run_doesnt_block_a_close(self):
        run = self.swept([self.CLOSE])
        self.work_item_run("finished", "dropped")
        run = self.engine.approve(run)
        self.work_item.close.assert_called_once()
        self.assertEqual(run.left_alone, [])

    def test_a_finished_run_doesnt_block_a_comment(self):
        run = self.swept([{**self.COMMENT, "key": "1"}])
        self.work_item_run("finished", "merged")
        self.engine.approve(run)
        self.work_item.report.assert_called_once()

    def test_nothing_left_alone_sends_no_notice(self):
        self.engine.approve(self.swept([self.CLOSE]))
        self.assertEqual(self.left_notices(), [])

    def test_whats_left_alone_survives_a_failure_and_is_told_once(self):
        run = self.swept([self.CLOSE, self.COMMENT])
        self.work_item_run("working")
        self.work_item.report.side_effect = ToolError("gh down")
        run = self.engine.approve(self.engine.approve(run))
        self.assertEqual((run.stands, len(run.left_alone), self.left_notices()), ("stop", 1, []))
        self.work_item.report.side_effect = None
        run = self.engine.retry(run)
        self.assertEqual((run.landed, len(run.left_alone), len(self.left_notices())), ("swept", 1, 1))

    def test_a_failure_doesnt_repeat_what_went_through(self):
        run = self.engine.approve(self.swept([self.CREATE, self.CLOSE]))
        self.work_item.close.side_effect = ToolError("gh down")
        run = self.engine.approve(run)
        self.assertEqual(run.stands, "stop")
        self.work_item.close.side_effect = None
        run = self.engine.retry(run)
        self.assertEqual(run.landed, "swept")
        self.work_item.create.assert_called_once()
        self.assertEqual(self.work_item.close.call_count, 2)

class Learning(unittest.TestCase):
    """The learn sweep, on three runs with the same finding and one with a one-off."""

    GUARD = {"guard": "test", "test": "A query without a tenant fails.", "check": "The query helper refuses one."}
    SAME = {"action": "create", "title": "Check the tenant", "body": "Add this line to CLAUDE.md.", "size": "S", "risk": "low", "why": "Keeps failing", "key": "review:blocking:app.query.py", **GUARD}
    OTHER = {**SAME, "title": "Other", "key": "review:blocking:app.rows.py"}
    ONCE = {"action": "decision", "line": "Mind the typos.", "why": "A typo", "runs": ["14"]}

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.mine = self.root / "mine"
        patched = mock.patch.dict(os.environ, {"WORKSHOP_PROMPTS": str(self.mine / "prompts"), "WORKSHOP_REPOS": str(self.mine / "repos")})
        patched.start()
        self.addCleanup(patched.stop)
        self.tools, self.work_item = FakeTools(self.root), mock.Mock()
        self.work_item.backlog.return_value = []
        self.work_item.create.return_value = "9"
        self.work_item.closed.return_value = False  # a bare Mock's answer is truthy, which would release every approved key
        self.source = SweepSource(self.work_item, "learn", [])
        self.now = time.time()  # the store stamps its events with the real time
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: self.source, FakeThrottle(), clock=lambda: self.now)
        failed_rounds(self.engine.store, self.root, self.now)
        for key in ("12", "13"):  # a second correction
            put(self.engine.store, self.engine.store.load("r", key), "security.md", found("app/rows.py:5", "Unbounded."), self.now - 2.5 * DAY)

    def start(self):
        return self.engine.start("r", "sweep-learn-2", self.root, "main", load("sweep-learn"), self.source, sweeping="learn")

    def agent_writes(self, run, proposals):
        files = self.engine.store.files(run)
        (files / "sweep.md").write_text("Looked around.\n\nVERDICT: DONE\n")
        (files / "proposals.json").write_text(json.dumps(proposals))
        self.tools.statuses[run.step_agent] = "idle"
        return self.engine.advance(run)

    def swept(self, *proposals):
        return self.agent_writes(self.start(), list(proposals))

    def logged(self, kind):
        return [e for e in self.engine.store.history() if e.get("held_as", e["type"]) == kind and e["key"] == "sweep-learn-2"]

    def refused(self):
        return [e["why"] for e in self.logged("not_asked")]

    def test_the_rounds_are_in_its_folder_before_its_agent_is_asked(self):
        files = self.engine.store.files(self.start())
        self.assertIn(f"`{files / 'rounds' / '11' / 'ai-review-1.md'}`", (files / "rounds.md").read_text())
        prompt = self.tools.prompts[-1][1]
        self.assertIn(f"{files}/rounds-earlier.md", prompt)
        self.assertIn('"runs"', prompt)
        self.assertIn("`review:blocking:app.query.py`", (files / "rounds.md").read_text())

    def test_the_finding_in_three_runs_is_asked_with_all_three_and_the_one_off_is_not(self):
        run = self.swept(self.ONCE, self.SAME)
        self.assertEqual(run.reason, "1 of 1: Create a work item: Check the tenant?")
        self.assertIn("From: 11, 12, 13", self.engine.proposal(run))
        self.assertEqual(self.refused(), ["a finding on one PR isn't a rule yet"])
        self.assertEqual(self.engine.approve(run).landed, "swept")
        self.work_item.create.assert_called_once()
        self.assertIn("seen on 3 PRs\n\nSeen in: 11, 12, 13", self.work_item.create.call_args.args[1])
        self.assertEqual(self.logged("created")[0]["title"], "Check the tenant")

    def test_runs_on_the_same_pr_are_one(self):
        a_run(self.engine.store, self.root, "fix-11", pr="https://x/pull/11", files=[("ai-review.md", "Again.\n\nVERDICT: CHANGES_NEEDED\n", self.now - 60)])
        run = self.swept({**self.ONCE, "runs": ["11", "fix-11"]}, {**self.ONCE, "runs": ["11", "12", "fix-11"]})
        self.assertIn("From: 11, 12, fix-11 (2 PRs)", self.engine.proposal(run))
        self.assertEqual(len(self.refused()), 1)

    def test_a_run_without_rounds_isnt_asked(self):
        run = self.swept({**self.ONCE, "runs": ["11", "99"]}, {**self.ONCE, "runs": []}, {"action": "close", "key": "1", "why": "Done"})
        self.assertEqual(self.refused(), ["it cites runs that have no rounds: 99", "it cites no runs", "a learn sweep proposes only new work items and standing decisions"])
        self.assertEqual((run.stands, run.landed), ("finished", "swept"))
        self.work_item.create.assert_not_called()

    def test_old_rounds_alone_arent_proposed_again(self):
        log(self.engine.store, "sweep-learn-1", "claimed", self.now - 1.5 * DAY)
        log(self.engine.store, "sweep-learn-1", "swept", self.now - 1.4 * DAY)
        run = self.swept(self.OTHER, self.SAME)  # only PRs 12 and 13 have the other, from days before that sweep
        self.assertEqual(self.refused(), ["nothing behind it is new since the last sweep"])
        self.assertEqual(run.reason, "1 of 1: Create a work item: Check the tenant?")

    def corrections(self):
        return [(e["correction"], e["state"], e.get("work_item")) for e in self.engine.store.history() if e["type"] == "correction"]

    def test_a_key_is_proposed_once(self):
        run = self.swept(self.SAME, {**self.SAME, "title": "Again"})
        self.assertEqual(self.refused(), ["another proposal here has the same key"])
        run.stands = "working"  # as a resume at the gate would
        self.engine.advance(run)
        self.assertEqual(self.corrections(), [(self.SAME["key"], "proposed", None)])
        self.engine.start("r", "sweep-learn-3", self.root, "main", load("sweep-learn"), self.source, sweeping="learn")
        later = self.engine.store.load("r", "sweep-learn-3")
        self.agent_writes(later, [self.SAME])
        why = [e["why"] for e in self.engine.store.history() if e["type"] == "not_asked" and e["key"] == "sweep-learn-3"]
        self.assertEqual(why, ["it's already proposed and waiting for you"])

    def test_a_yes_files_a_work_item_with_the_test_and_guard_in_its_done_when(self):
        run = self.engine.approve(self.swept(self.SAME))
        self.assertEqual(run.landed, "swept")
        self.assertEqual(
            self.work_item.create.call_args.args[1],
            "Add this line to CLAUDE.md.\n\n## Done when\n\n"
            "- A test that fails on the mistake and passes once the guard is in: A query without a tenant fails.\n"
            "- The guard (test): The query helper refuses one.\n\n"
            "Correction: review:blocking:app.query.py, seen on 3 PRs\n\nSeen in: 11, 12, 13\n\nProposed by workshop's learn sweep.",
        )
        self.assertEqual(self.corrections()[-1], (self.SAME["key"], "approved", "9"))

    def sweep_again(self):
        self.engine.start("r", "sweep-learn-3", self.root, "main", load("sweep-learn"), self.source, sweeping="learn")
        return self.agent_writes(self.engine.store.load("r", "sweep-learn-3"), [self.SAME])

    def test_a_work_item_closed_before_any_run_releases_its_key(self):
        self.engine.approve(self.swept(self.SAME))
        self.work_item.closed.return_value = True
        for key in ("18", "19"):  # ahead of the release's time, which is the real one
            a_run(self.engine.store, self.root, key, files=[("ai-review.md", FINDING, self.now + 60)])
        run = self.sweep_again()
        self.assertEqual(self.corrections()[-2:], [(self.SAME["key"], "released", "9"), (self.SAME["key"], "proposed", None)])
        self.assertEqual(run.reason, "1 of 1: Create a work item: Check the tenant?")

    def test_a_closed_markdown_work_item_releases_its_key(self):
        folder = self.root / "intents"
        folder.mkdir()
        work_items = MarkdownSource(folder)
        self.source = SweepSource(work_items, "learn", [])
        self.engine.approve(self.swept(self.SAME))
        key = self.corrections()[-1][2]
        self.sweep_again()
        self.assertEqual(self.corrections()[-1], (self.SAME["key"], "approved", key))
        work_items.close(key, "not wanted")
        self.engine.start("r", "sweep-learn-4", self.root, "main", load("sweep-learn"), self.source, sweeping="learn")
        self.assertEqual(self.corrections()[-1], (self.SAME["key"], "released", key))

    def test_a_work_item_with_a_run_isnt_asked_about(self):
        self.engine.approve(self.swept(self.SAME))
        a_run(self.engine.store, self.root, "9")
        self.sweep_again()
        self.work_item.closed.assert_not_called()

    def test_a_failed_ask_leaves_the_key_held(self):
        self.engine.approve(self.swept(self.SAME))
        self.work_item.closed.side_effect = ToolError("no network")
        self.sweep_again()
        history = self.engine.store.history()
        self.assertEqual([e["reason"] for e in history if e["type"] == "check_failed"], ["no network"])
        self.assertEqual(self.corrections()[-1], (self.SAME["key"], "approved", "9"))
        self.assertEqual([e["why"] for e in history if e["type"] == "not_asked" and e["key"] == "sweep-learn-3"], ["it's approved as 9, which hasn't landed"])

    def test_your_no_is_in_the_ledger(self):
        self.engine.reject(self.swept(self.SAME), "n")
        self.assertEqual(self.corrections()[-1], (self.SAME["key"], "rejected", None))

    def test_a_guard_has_to_say_what_it_is_and_how_it_fails(self):
        prompt = {**self.SAME, "guard": "prompt"}
        for given, why in (
            ({**self.SAME, "key": "review:blocking:nowhere.py"}, "it names no correction from the rounds"),
            ({**self.SAME, "guard": "", "test": ""}, "it has no guard, test"),
            ({**self.SAME, "guard": "hope"}, "its guard isn't one of lint, test, qa, standard, prompt"),
            (prompt, "a prompt line needs a `because`, saying why nothing deterministic fits"),
        ):
            with self.subTest(why):
                self.setUp()
                self.swept(given)
                self.assertEqual((self.refused(), self.corrections()), ([why], []))
        self.setUp()
        self.assertEqual(self.swept({**prompt, "because": "It's a judgement."}).stands, "wait")

    def test_nothing_left_to_ask_ends_quietly(self):
        run = self.swept(self.ONCE)
        self.assertEqual((run.stands, run.landed, run.left_alone, self.tools.notes), ("finished", "swept", [], []))

    def test_what_was_dropped_is_logged_once(self):
        run = self.swept(self.ONCE, self.SAME)
        run.stands = "working"  # as a resume at the gate would
        self.engine.advance(run)
        self.assertEqual(len(self.refused()), 1)

    def guided(self):
        run = self.engine.reject(self.swept(self.SAME), "Say it shorter")
        self.assertEqual(run.current["id"], "sweep")
        return run

    def test_guidance_keeps_the_runs_and_checks_against_the_same_rounds(self):
        run = self.swept(self.SAME)
        before = (self.engine.store.files(run) / "rounds.json").read_text()
        a_run(self.engine.store, self.root, "18", files=[("ai-review.md", "New.\n\nVERDICT: CHANGES_NEEDED\n", self.now)])
        run = self.engine.reject(run, "Say it shorter")
        self.assertEqual((self.engine.store.files(run) / "rounds.json").read_text(), before)
        self.assertIn("keys from `rounds.json`", (self.engine.store.files(run) / "prompt-sweep-1.md").read_text())
        run = self.agent_writes(run, [{**self.SAME, "body": "Shorter."}])
        self.assertEqual(run.landed, "swept")
        self.assertIn("Shorter.\n\n## Done when", self.work_item.create.call_args.args[1])

    def test_a_rewrite_the_rounds_dont_back_is_skipped_not_done(self):
        run = self.agent_writes(self.guided(), [{**self.SAME, "key": "review:blocking:nowhere.py"}])
        self.assertEqual((run.landed, len(self.refused())), ("swept", 1))
        self.work_item.create.assert_not_called()

    def forget(self, run, key):
        path = self.engine.store.files(run) / "rounds.json"
        index = json.loads(path.read_text())
        del index["corrections"][key]
        path.write_text(json.dumps(index))

    def test_nothing_is_taken_out_once_youve_answered(self):
        run = self.engine.approve(self.swept(self.SAME, self.OTHER))
        self.forget(run, self.OTHER["key"])
        self.engine.approve(run)
        self.assertEqual(self.refused(), [])
        self.assertEqual([call.args[0] for call in self.work_item.create.call_args_list], ["Check the tenant", "Other"])

    def test_a_retry_doesnt_take_out_what_was_already_done(self):
        both = [self.SAME, self.OTHER]
        run = self.engine.approve(self.engine.reject(self.swept(*both), "Say it shorter"))
        self.work_item.create.side_effect = ["50", ToolError("no network"), "51"]
        run = self.agent_writes(run, both)
        self.assertEqual((run.stands, run.applied), ("stop", [1]))
        self.forget(run, self.SAME["key"])
        run.stands = "working"  # as a resume would
        run = self.engine.advance(run)
        self.assertEqual((run.landed, self.refused(), self.work_item.create.call_count), ("swept", [], 3))

    DELETION = {"action": "create", "title": "Drop the tabs rule", "body": "Delete it.", "size": "S", "risk": "low", "why": "Unused", "removes": "Use tabs."}

    def test_a_deletion_waits_for_90_days_of_log(self):
        (self.root / "CLAUDE.md").write_text("# Rules\n\n- Use tabs.\n")
        self.swept(self.DELETION)
        self.assertIn("90 days", self.refused()[0])

    def test_a_rule_nothing_matched_in_90_days_can_be_deleted(self):
        (self.root / ".workshop" / "prompts").mkdir(parents=True)
        (self.root / ".workshop" / "prompts" / "ai-review.md").write_text("Use tabs.\n")
        log(self.engine.store, "11", "claimed", self.now - 91 * DAY)
        run = self.swept(self.DELETION, {**self.DELETION, "removes": "No such rule."})
        self.assertEqual(run.reason, "1 of 1: Create a work item: Drop the tabs rule?")
        self.assertNotIn("From:", self.engine.proposal(run))
        self.assertIn("isn't in the repo's rule files", self.refused()[0])
        self.engine.approve(run)
        self.assertNotIn("Seen in", self.work_item.create.call_args.args[1])


    DECISION = {"action": "decision", "line": "Scope every query to the tenant.", "why": "Keeps failing", "runs": ["11", "12", "13"]}
    CHOICES = "# Mine\n\n## Standing decisions\n\n- Use dev.\n\n## Reviews\n\n- Use dev.\n"

    def workflow(self, where="repos/r", text=CHOICES):
        path = self.mine / where / "workflow.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def test_a_standing_decision_shows_its_file_and_is_written_on_your_go(self):
        path = self.workflow(text="# Mine\n")
        run = self.swept(self.DECISION)
        self.assertEqual(run.reason, "1 of 1: Add the standing decision: Scope every query to the tenant.?")
        self.assertEqual(self.engine.proposal(run).splitlines()[-2:], ["From: 11, 12, 13", f"Into: {path}"])
        self.assertEqual(self.engine.choices(run)[0][0][0], "Write it")
        self.assertEqual(path.read_text(), "# Mine\n")
        run = self.engine.approve(run)
        self.assertEqual(path.read_text(), "# Mine\n\n## Standing decisions\n- Scope every query to the tenant.\n")
        self.assertEqual((run.landed, run.left_alone, len(self.logged("decision_kept"))), ("swept", [], 1))
        self.work_item.create.assert_not_called()

    def test_a_decision_that_holds_a_secret_is_left_alone_and_never_shown(self):
        path, token = self.workflow(), "ghp_" + "a1B2c3D4e5F6" * 3
        run = self.swept({**self.DECISION, "line": f"Sign in with {token}."})
        self.assertIn("looks to hold a GitHub token", run.reason)
        self.assertNotIn(token, run.reason + self.engine.proposal(run))
        run = self.engine.approve(run)
        self.assertEqual((run.landed, path.read_text(), self.logged("decision_kept")), ("swept", self.CHOICES, []))
        self.assertIn("the decision holds what looks like a GitHub token", run.left_alone[0])
        self.assertNotIn(token, str(run.left_alone) + str(self.logged("left_alone")))

    def test_it_says_when_every_repo_reads_the_file(self):
        path = self.workflow(".")
        self.assertIn(f"Into: {path}, which every repo reads", self.engine.proposal(self.swept(self.DECISION)))
        self.assertFalse((self.mine / "repos" / "r" / "workflow.md").exists())

    def test_a_standing_decision_is_removed_from_the_decisions_alone(self):
        path = self.workflow()
        run = self.swept({**self.DECISION, "line": "Use dev.", "remove": True})
        self.assertEqual((run.reason, self.engine.choices(run)[0][0][0]), ("1 of 1: Remove the standing decision: Use dev.?", "Remove it"))
        self.engine.approve(run)
        self.assertEqual(path.read_text(), "# Mine\n\n## Standing decisions\n\n\n## Reviews\n\n- Use dev.\n")

    def test_a_line_a_sweep_added_can_be_removed_where_another_section_follows(self):
        path = self.workflow()
        self.engine.approve(self.swept(self.DECISION))
        self.assertEqual(path.read_text(), "# Mine\n\n## Standing decisions\n\n- Use dev.\n- Scope every query to the tenant.\n\n## Reviews\n\n- Use dev.\n")
        self.assertEqual(learn.decisions(path), "- Use dev.\n- Scope every query to the tenant.")
        self.setUp()
        path = self.workflow(text=path.read_text())
        run = self.engine.approve(self.swept({**self.DECISION, "remove": True}))
        self.assertEqual((run.left_alone, path.read_text()), ([], self.CHOICES))

    def test_a_line_to_remove_that_isnt_a_decision_is_left_alone(self):
        path = self.workflow()
        run = self.engine.approve(self.swept({**self.DECISION, "line": "Use prod.", "remove": True}))
        self.assertIn("isn't one of the standing decisions", run.left_alone[0])
        self.assertEqual(path.read_text(), self.CHOICES)

    def test_a_decision_nothing_matched_can_be_removed_without_runs_after_90_days(self):
        self.workflow()
        log(self.engine.store, "11", "claimed", self.now - 91 * DAY)
        gone = {"action": "decision", "line": "Use dev.", "why": "Unused", "remove": True}
        run = self.swept(gone, {**gone, "remove": False})
        self.assertEqual(run.reason, "1 of 1: Remove the standing decision: Use dev.?")
        self.assertEqual(self.refused(), ["it cites no runs"])

    def test_a_wrapped_decision_nothing_matched_can_be_removed(self):
        path = self.workflow(text="## Standing decisions\n\n- Use dev\n  for tests.\n")
        log(self.engine.store, "11", "claimed", self.now - 91 * DAY)
        run = self.engine.approve(self.swept({"action": "decision", "line": "Use dev for tests.", "why": "Unused", "remove": True}))
        self.assertEqual((run.left_alone, path.read_text()), ([], "## Standing decisions\n\n"))

    def test_with_no_workflow_file_a_decision_is_yours_to_add(self):
        run = self.swept(self.DECISION)
        self.assertIn("Into: no workflow.md", self.engine.proposal(run))
        run = self.engine.approve(run)
        self.assertIn("add `- Scope every query to the tenant.` under ## Standing decisions", run.left_alone[0])
        self.assertEqual((run.landed, self.logged("left_alone")[0]["work_item"], list(self.mine.rglob("workflow.md"))), ("swept", "", []))

    def test_a_decision_reworded_after_your_guidance_isnt_written(self):
        path = self.workflow()
        run = self.engine.reject(self.swept(self.DECISION), "Say it shorter")
        run = self.agent_writes(run, [{**self.DECISION, "line": "Check the tenant."}])
        self.assertIn("you haven't said yes to this line, so if you want it, add `- Check the tenant.`", run.left_alone[0])
        self.assertEqual(path.read_text(), self.CHOICES)

    def test_a_yes_to_adding_a_line_doesnt_cover_removing_it(self):
        path = self.workflow()
        other = {**self.SAME, "title": "Other"}
        run = self.engine.reject(self.engine.approve(self.swept({**self.DECISION, "line": "Use dev."}, other)), "Reword")
        run = self.agent_writes(run, [{**self.DECISION, "line": "Use dev.", "remove": True}, other])
        self.assertIn("you haven't said yes", run.left_alone[0])
        self.assertEqual(path.read_text(), self.CHOICES)

    def test_a_line_you_agreed_is_still_written_after_guidance_on_another(self):
        path = self.workflow(text="# Mine\n")
        run = self.engine.reject(self.engine.approve(self.swept(self.DECISION, self.SAME)), "Reword the work item")
        self.agent_writes(run, [self.DECISION, self.SAME])
        self.assertIn("- Scope every query", path.read_text())

    def four_answered(self):
        """Three approved and the fourth guided, so the run is back with its agent."""
        path = self.workflow(text="# Mine\n")
        four = [self.SAME, self.OTHER, self.DECISION, {**self.DECISION, "line": "Name the tenant."}]
        run = self.swept(*four)
        for _ in range(3):
            run = self.engine.approve(run)
        self.assertTrue(run.reason.startswith("4 of 4:"), run.reason)
        return self.engine.reject(run, "Say it shorter"), four, path

    def assert_approved_three_done(self, run, path):
        self.assertEqual((run.landed, self.work_item.create.call_count), ("swept", 2))
        self.assertIn(f"- {self.DECISION['line']}", path.read_text())

    def test_an_approved_item_the_rework_broke_stops_the_run_before_anything_is_done(self):
        run, four, path = self.four_answered()
        rewritten = {**self.OTHER, "key": "review:blocking:nowhere.py"}
        run = self.agent_writes(run, [four[0], rewritten, four[2], {**four[3], "line": "Name it."}])
        self.assertEqual(run.stands, "stop")
        self.assertIn("You approved proposal 2, Create a work item: Other, but its rework isn't backed", run.reason)
        self.assertEqual([e["decided"] for e in self.logged("not_asked")], ["do"])
        proposals = self.engine.store.files(run) / "proposals.json"
        self.assertEqual(json.loads(proposals.read_text())[1], rewritten)
        self.work_item.create.assert_not_called()
        self.assertEqual((path.read_text(), run.landed), ("# Mine\n", ""))
        proposals.write_text(json.dumps([*four[:3], {**four[3], "line": "Name it."}]))
        run = self.engine.retry(run)
        self.assertEqual(run.applied, [1, 2, 3, 4])
        self.assert_approved_three_done(run, path)

    def test_an_approved_item_the_rework_added_that_a_rule_rejects_is_skipped(self):
        run, four, path = self.four_answered()
        run = self.agent_writes(run, [*four[:3], {**four[3], "line": "Name it."}, {**self.DECISION, "line": "Fifth line."}])
        self.assertTrue(run.reason.startswith("5 of 5:"), run.reason)
        with mock.patch("workshop.learn.unbacked", lambda *_: {4: "a rule changed"}):
            run = self.engine.approve(run)
        self.assertEqual((run.stands, run.landed), ("finished", "swept"), run.reason)
        line = "Add the standing decision: Fifth line.: you approved it, but it isn't backed: a rule changed."
        self.assertEqual([left for left in run.left_alone if "Fifth line." in left], [line])
        self.assertIn(f"Left alone: {line}", self.engine.explain(run))
        self.assertEqual([e["decided"] for e in self.logged("not_asked")], ["do"])
        self.assertEqual(json.loads((self.engine.store.files(run) / "proposals.json").read_text())[4], {"action": "skip"})
        self.assertNotIn("Fifth line.", path.read_text())
        self.assert_approved_three_done(run, path)

    def test_a_skipped_added_item_is_listed_once_though_filing_fails_and_is_retried(self):
        run, four, path = self.four_answered()
        run = self.agent_writes(run, [*four[:3], {**four[3], "line": "Name it."}, {**self.DECISION, "line": "Fifth line."}])
        self.work_item.create.side_effect = ToolError("gh down")
        with mock.patch("workshop.learn.unbacked", lambda *_: {4: "a rule changed"}):
            run = self.engine.approve(run)
        self.assertEqual(run.stands, "stop", run.reason)
        self.work_item.create.side_effect = None
        self.work_item.create.reset_mock()
        run = self.engine.retry(run)
        self.assertEqual(len([left for left in run.left_alone if "Fifth line." in left]), 1, run.left_alone)
        self.assertEqual(len(self.logged("not_asked")), 1)
        self.assert_approved_three_done(run, path)

    def test_a_changed_approved_item_still_stops_while_an_added_one_would_be_skipped(self):
        run, four, path = self.four_answered()
        rewritten = {**self.OTHER, "body": "Add this line to AGENTS.md."}
        fifth = {**self.DECISION, "line": "Fifth line."}
        run = self.agent_writes(run, [four[0], rewritten, four[2], {**four[3], "line": "Name it."}, fifth])
        self.assertTrue(run.reason.startswith("5 of 5:"), run.reason)
        with mock.patch("workshop.learn.unbacked", lambda *_: {1: "it changed", 4: "a rule changed"}):
            run = self.engine.approve(run)
        self.assertEqual(run.stands, "stop")
        self.assertIn("You approved proposal 2, Create a work item: Other, but its rework isn't backed: it changed.", run.reason)
        self.assertNotIn("Fifth line.", run.reason)
        self.assertEqual([e["what"] for e in self.logged("not_asked")], ["Create a work item: Other"])
        self.assertEqual(run.left_alone, [])
        self.assertEqual(json.loads((self.engine.store.files(run) / "proposals.json").read_text())[4], fifth)
        self.work_item.create.assert_not_called()
        self.assertEqual(path.read_text(), "# Mine\n")

    def test_only_what_the_rework_changed_is_checked_again(self):
        run, four, path = self.four_answered()
        with mock.patch("workshop.learn.unbacked", lambda proposals, *_: dict.fromkeys(range(len(proposals)), "no")):
            run = self.agent_writes(run, [*four[:3], {**four[3], "line": "Name it."}])
        self.assertEqual([(e["what"], e["decided"]) for e in self.logged("not_asked")], [("Add the standing decision: Name it.", "guide")])
        self.assertEqual(json.loads((self.engine.store.files(run) / "proposals.json").read_text())[3], {"action": "skip"})
        self.assert_approved_three_done(run, path)

    def test_an_approved_item_is_filed_though_a_rule_changed_between_rounds(self):
        run, four, path = self.four_answered()
        self.forget(run, self.SAME["key"])
        run = self.agent_writes(run, [*four[:3], {**four[3], "line": "Name it."}])
        self.assertEqual(self.refused(), [])
        self.assertEqual([call.args[0] for call in self.work_item.create.call_args_list], ["Check the tenant", "Other"])
        self.assert_approved_three_done(run, path)

    def test_without_the_list_you_answered_an_approved_item_stops_the_run(self):
        run, four, _ = self.four_answered()
        (self.engine.store.files(run) / "proposals-answered.json").unlink()  # reworked before this shipped
        self.forget(run, self.SAME["key"])
        run = self.agent_writes(run, [*four[:3], {**four[3], "line": "Name it."}])
        self.assertEqual(run.stands, "stop")
        self.assertIn("You approved proposal 1,", run.reason)
        self.assertEqual([e["decided"] for e in self.logged("not_asked")], ["do"])
        self.work_item.create.assert_not_called()

    def test_a_declined_decision_is_remembered_by_its_line(self):
        self.engine.reject(self.swept(self.DECISION), "n")
        self.assertEqual(self.engine.store.read("sweeps.json")["r/learn"]["declined"], ["Scope every query to the tenant."])

    def test_a_decision_of_more_than_one_line_is_a_stop(self):
        for line in ("One.\n## Standing decisions", "One.\n", ["One."], "- "):
            with self.subTest(line):
                self.setUp()
                run = self.swept({**self.DECISION, "line": line})
                self.assertEqual(run.stands, "stop")
                self.assertIn("line isn't one line", run.reason)

class Prepare(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.tools, self.work_item = FakeTools(self.root), FakeWorkItems()
        self.source = PrepareSource(self.work_item, {})
        self.now = [1000.0]
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: self.source, FakeThrottle(), clock=lambda: self.now[0])

    def lists(self, *cells, labels=("size-s", "risk-low")):
        """The real check of `without_me.queue`, with the repo listing `cells` and each work item labelled `labels`."""
        cfg = {"repos": {"r": {"without_me": {"queue": list(cells)}} if cells else {}}}
        patch = mock.patch("workshop.without_me.prepare_source", lambda *_: self.source)
        patch.start()
        self.addCleanup(patch.stop)
        self.work_item.labelled = [*labels, "designed"]  # the sign-off labels it before the queueing
        self.engine.off_list_for = lambda run, keys: off_list(self.engine, cfg, run.repo, keys, it=run.key.removeprefix("prep-"))

    def start(self, at=0):
        return self.engine.start("r", "prep-7", self.root, "main", load("large"), self.source, preparing=True, at=at)

    def agree(self, run, name="requirements", text="## Decision\n\nAsk: B?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n\n### What\n\nA thing.\n\nVERDICT: READY\n"):
        (self.engine.store.files(run) / f"{name}.md").write_text(text)
        self.tools.statuses[run.step_agent] = "idle"
        return self.engine.advance(run)

    def test_nothing_reaches_the_work_item_while_you_talk(self):
        run = self.start()
        self.tools.statuses[run.step_agent] = "idle"
        self.engine.advance(run)
        self.assertEqual((self.work_item.reports, self.work_item.moves, self.work_item.claimed, self.work_item.tags, self.work_item.text), ([], [], [], [], "Body"))

    def test_an_agent_going_quiet_is_your_turn_not_a_stop(self):
        run = self.start()
        for status in ("idle", "blocked", "done"):
            self.tools.statuses[run.step_agent] = status
            run = self.engine.advance(run)
            self.assertEqual((run.stands, run.label), ("working", "held"))

    def test_a_turn_that_goes_on_keeps_its_start(self):
        run = self.start()

        def after(status):
            self.now[0] += 100
            self.tools.statuses[run.step_agent] = status
            return self.engine.advance(run).turn_at

        began = after("idle")
        self.assertEqual((after("blocked"), after("done")), (began, began))
        after("working")
        self.assertEqual(after("idle"), began + 400)

    def test_your_turn_is_announced_once(self):
        run = self.start()
        for status in ("idle", "working", "idle"):
            self.tools.statuses[run.step_agent] = status
            run = self.engine.advance(run)
        self.assertEqual(len([n for n in self.tools.notes if "prep-7" in n]), 1)

    def test_a_long_conversation_has_no_time_limit(self):
        run = self.start()
        self.now[0] += 10 * STEP_TIMEOUT
        self.assertEqual(self.engine.advance(run).stands, "working")

    def test_a_draft_without_a_verdict_is_not_agreed(self):
        run = self.start()
        run = self.agree(run, text="Still working this out\n")
        self.assertEqual((run.stands, run.current["id"], run.label), ("working", "interview-work-item-requirements", "held"))

    def test_an_agent_that_dies_stops_the_run(self):
        run = self.start()
        self.tools.statuses[run.step_agent] = "gone"
        self.assertEqual(self.engine.advance(run).stands, "stop")

    def test_your_yes_goes_to_the_work_item_and_the_design_follows_with_no_gate(self):
        run = self.agree(self.start())
        self.assertEqual((run.stands, run.current["id"]), ("working", "interview-work-item-design"))
        self.assertIn("### What", self.work_item.text)
        self.assertEqual(self.work_item.tags, ["planned"])

    def test_the_brief_is_for_you_not_the_work_item(self):
        report = "## Decision\n\nAsk: Good?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n\n### What\n\nA thing.\n\nVERDICT: READY\n"
        self.agree(self.start(), text=report)
        self.assertNotIn("Decision", self.work_item.text)
        self.assertNotIn("Ask:", self.work_item.text)
        self.assertIn("### What", self.work_item.text)

    def test_a_report_for_a_person_opens_with_a_brief(self):
        self.engine.start("r", "prep-7", self.root, "main", {"name": "x", "steps": [{"id": "look", "kind": "agent", "prompt": "build.md", "read_only": True}]}, self.source)
        self.assertIn("## Decision", self.tools.prompts[-1][1])

    def test_in_a_talk_you_are_asked_there_not_through_a_brief(self):
        self.start()
        self.assertNotIn("## Decision", self.tools.prompts[-1][1])

    def test_a_pr_description_isnt_given_one_but_a_question_is(self):
        pipeline = {"name": "x", "steps": [{"id": "build", "kind": "agent", "prompt": "build.md"}]}
        self.engine.start("r", "prep-7", self.root, "main", pipeline, self.source)
        self.assertNotIn("## Decision", self.tools.prompts[-1][1])
        self.assertIn("Recommendation:", self.tools.prompts[-1][1])

    def test_your_go_writes_that_section_and_label(self):
        run = self.agree(self.start())
        self.assertTrue(self.work_item.text.startswith("## Requirements\n\n### What"))
        self.assertTrue(self.work_item.text.endswith("## Original work item\n\nBody"))
        self.assertNotIn("VERDICT", self.work_item.text)
        self.assertEqual(self.work_item.tags, ["planned"])
        self.assertEqual(self.work_item.reports, [f"{PREFIX} Signed off the requirements."])
        self.assertEqual(run.current["id"], "interview-work-item-design")

    def test_a_pass_on_a_talk_you_agreed_still_writes_it(self):
        self.tools.changed = [" M terraform/.terraform.lock.hcl"]
        run = self.start()
        self.tools.changed = ["MM terraform/.terraform.lock.hcl"]
        run = self.agree(run)
        self.assertEqual((run.stands, self.work_item.text), ("stop", "Body"))
        self.tools.changed = []
        run = self.engine.accept(run, "only a lock file")
        self.assertTrue(self.work_item.text.startswith("## Requirements\n\n### What"))
        self.assertIn(f"{PREFIX} Signed off the requirements.", self.work_item.reports)
        self.assertEqual(run.current["id"], "interview-work-item-design")

    def test_a_send_on_never_skips_the_write_of_a_talk_you_agreed(self):
        self.tools.changed = [" M terraform/.terraform.lock.hcl"]
        run = self.start()
        self.tools.changed = ["MM terraform/.terraform.lock.hcl"]
        run = self.agree(run)
        self.tools.changed = []
        with self.assertRaisesRegex(KeyError, "can't skip ahead from interview-work-item-requirements"):
            self.engine.send_to(run, "interview-work-item-design", "Go on")
        self.assertEqual((run.stands, run.current["id"], self.work_item.text), ("stop", "interview-work-item-requirements", "Body"))

    def test_a_failed_write_stops_on_the_step_and_keeps_the_report(self):
        run = self.start()
        self.work_item.rewrite = mock.Mock(side_effect=ToolError("gh down"))
        run = self.agree(run)
        self.assertEqual((run.stands, run.current["id"]), ("stop", "interview-work-item-requirements"))
        self.assertTrue((self.engine.store.files(run) / "requirements.md").exists())

    def test_the_design_talk_agrees_a_size_from_the_choices_jira_offers(self):
        self.source.estimate_choices = lambda key: ["Small (3 Days)", "Medium (1 Week)"]
        run = self.agree(self.start())
        self.assertIn("Small (3 Days); Medium (1 Week)", self.tools.prompts[-1][1])
        self.assertIn("ESTIMATE:", self.tools.prompts[-1][1])

    def test_the_requirements_talk_doesnt_estimate(self):
        self.source.estimate_choices = lambda key: ["Small (3 Days)"]
        self.start()
        self.assertNotIn("ESTIMATE:", self.tools.prompts[-1][1])

    def test_your_yes_sets_the_size_and_keeps_the_line_off_the_work_item(self):
        set_to = []
        self.source.estimate_choices = lambda key: ["Small (3 Days)"]
        self.source.set_estimate = lambda key, value: set_to.append((key, value))
        run = self.agree(self.start())
        self.agree(run, "design", "### What\n\nA way.\n\nESTIMATE: Small (3 Days)\nQUEUE: hold\nVERDICT: READY\n")
        self.assertEqual(set_to, [("prep-7", "Small (3 Days)")])
        self.assertNotIn("ESTIMATE", self.work_item.text)

    def test_a_resume_after_a_failed_write_retries_the_write_not_the_talk(self):
        run = self.start()
        rewrite, prompts = self.work_item.rewrite, len(self.tools.prompts)
        self.work_item.rewrite = mock.Mock(side_effect=ToolError("too long"))
        run = self.agree(run)
        self.work_item.rewrite = rewrite
        run = self.engine.resume(run)
        self.assertEqual((run.stands, run.current["id"]), ("working", "interview-work-item-design"))
        self.assertIn("### What", self.work_item.text)
        self.assertFalse(any("requirements" in p[1].lower() and "brainstorm" in p[1].lower() for p in self.tools.prompts[prompts:]))
        self.assertEqual(len([e for e in self.engine.store.history() if e.get("type") == "spent" and e.get("step") == "interview-work-item-requirements"]), 1)

    def test_the_agent_has_the_workspace_to_itself(self):
        run = self.start()
        self.assertEqual(run.step_pane, "")

    def test_a_pane_you_closed_is_replaced(self):
        run = self.agree(self.start())
        self.tools.lost = {run.pane}
        run = self.agree(run, "design")
        self.assertEqual((run.stands, run.current["id"]), ("working", "queue"))

    def test_design_is_a_fresh_agent(self):
        first = self.start()
        agent, pane = first.step_agent, first.pane
        run = self.agree(first)
        self.assertNotEqual(run.step_agent, agent)
        self.assertIn(pane, self.tools.closed)

    def test_only_your_yes_to_the_design_moves_the_work_item(self):
        forwarded = []
        self.work_item.forward = lambda key, move: forwarded.append((key, move))
        run = self.agree(self.start())
        self.assertEqual(forwarded, [])
        self.agree(run, "design", "### How\n\nLike so.\n\nQUEUE: hold\nVERDICT: READY\n")
        self.assertEqual(forwarded, [("7", "designed")])

    def medium(self, text):
        return self.agree(self.engine.start("r", "prep-7", self.root, "main", load("medium"), self.source, preparing=True, until=1), "interview-work-item", text)

    def test_a_medium_talks_yes_signs_off_the_design_and_queues_with_no_plan_label(self):
        forwarded = []
        self.work_item.forward = lambda key, move: forwarded.append(move)
        self.work_item.label = "ai"
        self.lists("S-low")
        run = self.medium("### How\n\nLike so.\n\nQUEUE: 1\nVERDICT: READY\n")
        self.assertTrue(self.work_item.text.startswith("## Design\n\n### How"))
        self.assertEqual(self.work_item.tags, ["designed", "ai"])
        self.assertEqual((forwarded, run.stands, run.landed_as), (["designed"], "finished", "queued"))
        self.assertIn(str(self.engine.store.files(run) / "interview-work-item.md"), self.tools.prompts[0][1])

    def test_a_medium_talk_held_back_stays_designed(self):
        self.work_item.label = "ai"
        self.medium("### How\n\nLike so.\n\nQUEUE: hold\nVERDICT: READY\n")
        self.assertEqual(self.work_item.tags, ["designed"])

    def draft(self):
        run = self.engine.start("r", "prep-7", self.root, "main", load("prepare-draft"), self.source, preparing=True, until=1)
        (self.engine.store.files(run) / "draft.md").write_text("### Summary\n\nA draft.\n")
        self.tools.statuses[run.step_agent] = "idle"
        return self.engine.advance(run)

    def written(self):
        return (self.work_item.text, self.work_item.tags, self.work_item.reports, self.work_item.moves)

    def test_the_drafting_agent_opens_the_draft_with_notes_coming_back_to_it(self):
        run = self.draft()
        files, prompt = self.engine.store.files(run), self.tools.prompts[0][1]
        pane = run.step_pane or run.pane
        self.assertIn(f"--target-pane {pane} ", prompt)
        self.assertIn(f'PLANNOTATOR_TUI_FILE="{files}/draft.md" --env PLANNOTATOR_TUI_DELIVER_TO={pane}\n', prompt)
        for asked in ("`**Recommended:**`", "in at most 12,000 characters", "in at most 2,500 characters", "what the draft left out", "Revise again only when they ask"):
            self.assertIn(asked, prompt)

    def test_a_draft_and_its_revision_wait_on_you_and_write_nothing(self):
        run = self.draft()
        for status in ("working", "idle"):  # your notes arrive, and it revises
            self.now[0] += 10 * STEP_TIMEOUT
            self.tools.statuses[run.step_agent] = status
            run = self.engine.advance(run)
        self.assertEqual((run.stands, run.label), ("working", "held"))
        self.assertEqual(len([n for n in self.tools.notes if "prep-7" in n]), 1)
        self.assertEqual(self.written(), ("Body", [], [], []))

    def test_talk_in_a_draft_starts_the_talk_in_the_same_run_from_the_draft(self):
        for said, talk, report, label in (("TALK", "interview-work-item", "interview-work-item", "designed"), ("TALK_LARGE", "interview-work-item-requirements", "requirements", "planned")):
            self.setUp()
            run = self.agree(self.engine.start("r", "prep-7", self.root, "main", load("prepare-draft"), self.source, preparing=True, until=1), "write-work-item", f"VERDICT: {said}\n")
            self.assertEqual((run.stands, run.current["id"], run.current["interactive"], run.landed), ("working", talk, True, ""), said)
            self.assertEqual(self.written(), ("Body", [], [], []), said)
            files = self.engine.store.files(run)
            self.assertIn(f"Where `{files}/draft.md` exists, this talk follows a draft", self.tools.prompts[-1][1], said)
            run = self.agree(run, report, "### What\n\nA thing.\n\nQUEUE: hold\nVERDICT: READY\n")
            self.assertEqual((run.stands, run.landed, self.work_item.tags), ("finished", label, [label]), said)

    def test_your_go_on_a_draft_writes_what_the_talks_yes_does(self):
        report = "### How\n\nLike so.\n\nHANDOFF: 9 | Do the rest.\nESTIMATE: Small\nPR: One\nPR: Two\nQUEUE: 1\nVERDICT: READY\n"
        seen = []
        for pipeline, step in (("medium", "interview-work-item"),("prepare-draft", "write-work-item")):
            self.setUp()
            calls = []
            self.work_item.forward = lambda key, move: calls.append(("forward", key, move))
            self.work_item.hand_on = lambda key, target, what: calls.append(("hand_on", key, target, what))
            self.work_item.add_part = lambda original, blocker, title, body: calls.append(("add_part", blocker, title, body)) or "8"
            self.source.set_estimate = lambda key, value: calls.append(("estimate", key, value))
            run = self.agree(self.engine.start("r", "prep-7", self.root, "main", load(pipeline), self.source, preparing=True, until=1), step, report)
            seen.append((self.written(), calls, run.stands, run.landed_as))
        self.assertEqual(seen[0], seen[1])
        self.assertTrue(seen[1][0][0].startswith("## Design\n\n### How"))
        self.assertEqual(seen[1][0][1], ["designed"])
        self.assertEqual({call[0] for call in seen[1][1]}, {"forward", "hand_on", "add_part", "estimate"})

    OUTLINE = "TOPIC: settled | Names | What is it called?\nTOPIC: explore | Engine | Where do the steps go?\nTOPIC: light | Stats | How is it counted?\nVERDICT: READY\n"

    def staged(self, outline=OUTLINE):
        run = self.engine.start("r", "prep-7", self.root, "main", load("prepare-staged"), self.source, preparing=True, until=2)
        return self.agree(run, "outline", outline)

    def test_a_staged_outline_starts_a_step_for_each_sub_topic_not_settled_in_its_order(self):
        swapped = "TOPIC: light | Stats | How is it counted?\nTOPIC: settled | Names | What is it called?\nTOPIC: explore | Engine | Where do the steps go?\nVERDICT: READY\n"
        for outline, order in ((self.OUTLINE, [("explore-2", "Engine", "Where do the steps go?"), ("light-3", "Stats", "How is it counted?")]), (swapped, [("light-1", "Stats", "How is it counted?"), ("explore-3", "Engine", "Where do the steps go?")])):
            self.setUp()
            run = self.staged(outline)
            files = self.engine.store.files(run)
            for id, title, question in order:
                self.assertEqual((run.stands, run.current["id"], run.current["model"]), ("working", id, "opus" if id.startswith("explore") else "sonnet"))
                self.assertIn(f"{title}. Its open question: {question}", self.tools.prompts[-1][1])
                if id.startswith("light"):
                    self.assertIn(f'PLANNOTATOR_TUI_FILE="{files}/{id}-draft.md"', self.tools.prompts[-1][1])
                self.assertEqual(self.written(), ("Body", [], [], []))
                run = self.agree(run, id, "### Agreed\n\nA part.\n\nVERDICT: READY\n")
            self.assertEqual((run.current["id"], [s["id"] for s in run.pipeline["steps"]]), ("join", ["outline", *(id for id, _, _ in order), "join", "queue"]))
            joining = self.tools.prompts[-1][1]
            for line in ("Names (settled): What is it called?", "Engine (explore): Where do the steps go?", "Stats (light): How is it counted?", *(f"`{files}/{id}.md`" for id, _, _ in order)):
                self.assertIn(line, joining)
            self.assertEqual(self.written(), ("Body", [], [], []))
            run = self.agree(run, "join", "### How\n\nLike so.\n\nQUEUE: hold\nVERDICT: READY\n")
            self.assertEqual((run.stands, run.landed, self.work_item.tags), ("finished", "designed", ["designed"]))
            self.assertTrue(self.work_item.text.startswith("## Design\n\n### How"))

    def test_your_yes_at_the_join_writes_what_the_talks_yes_does(self):
        report = "### How\n\nLike so.\n\nHANDOFF: 9 | Do the rest.\nESTIMATE: Small\nPR: One\nPR: Two\nQUEUE: 1\nVERDICT: READY\n"
        seen = []
        for staged in (False, True):
            self.setUp()
            calls = []
            self.work_item.forward = lambda key, move: calls.append(("forward", key, move))
            self.work_item.hand_on = lambda key, target, what: calls.append(("hand_on", key, target, what))
            self.work_item.add_part = lambda original, blocker, title, body: calls.append(("add_part", blocker, title, body)) or "8"
            self.source.set_estimate = lambda key, value: calls.append(("estimate", key, value))
            if staged:
                run = self.agree(self.staged("TOPIC: settled | All | Is it known?\nVERDICT: READY\n"), "join", report)
            else:
                run = self.agree(self.engine.start("r", "prep-7", self.root, "main", load("medium"), self.source, preparing=True, until=1), "interview-work-item", report)
            seen.append((self.written(), calls, run.stands, run.landed_as))
        self.assertEqual(seen[0], seen[1])
        self.assertEqual({call[0] for call in seen[1][1]}, {"forward", "hand_on", "add_part", "estimate"})

    def test_a_staged_run_stopped_in_a_sub_topic_resumes_there_and_runs_each_once(self):
        run = self.staged()
        for id in ("explore-2", "light-3"):
            self.tools.statuses[run.step_agent] = "gone"
            run = self.engine.advance(run)
            self.assertEqual((run.stands, run.current["id"]), ("stop", id))
            run = self.engine.resume(self.engine.store.load("r", "prep-7"))
            self.assertEqual((run.stands, run.current["id"], run.until), ("working", id, 4))
            run = self.agree(run, id, "### Agreed\n\nA part.\n\nVERDICT: READY\n")
        self.assertEqual([s["id"] for s in run.pipeline["steps"]], ["outline", "explore-2", "light-3", "join", "queue"])
        self.assertEqual(run.current["id"], "join")

    def test_a_pass_on_an_outline_you_agreed_still_starts_its_sub_topics(self):
        self.tools.changed = [" M terraform/.terraform.lock.hcl"]
        run = self.engine.start("r", "prep-7", self.root, "main", load("prepare-staged"), self.source, preparing=True, until=2)
        self.tools.changed = ["MM terraform/.terraform.lock.hcl"]
        run = self.agree(run, "outline", self.OUTLINE)
        self.assertEqual((run.stands, run.current["id"]), ("stop", "outline"))
        self.tools.changed = []
        (self.engine.store.files(run) / "outline.md").write_text("TOPIC: deep | Engine | Where?\nVERDICT: READY\n")
        run = self.engine.accept(run, "only a lock file")
        self.assertEqual((run.stands, run.current["id"]), ("stop", "outline"))
        self.assertIn("TOPIC: deep", run.reason)
        (self.engine.store.files(run) / "outline.md").write_text(self.OUTLINE)
        run = self.engine.accept(run, "fixed the outline")
        self.assertEqual((run.current["id"], run.until), ("explore-2", 4))

    def test_a_send_on_never_skips_the_sub_topics_you_agreed(self):
        run = self.staged()
        run.step, run.stands, run.phase = 0, "stop", ""
        with self.assertRaisesRegex(KeyError, "can't skip ahead from outline"):
            self.engine.send_to(run, next(s["id"] for s in run.pipeline["steps"][1:]), "Go on")
        self.assertEqual((run.stands, run.current["id"]), ("stop", "outline"))

    def test_an_outline_line_that_cant_be_read_stops_and_names_it(self):
        for outline in ("TOPIC: deep | Engine | Where?\nVERDICT: READY\n", "No topics.\nVERDICT: READY\n"):
            self.setUp()
            run = self.staged(outline)
            self.assertEqual((run.stands, run.current["id"]), ("stop", "outline"))
            self.assertIn("TOPIC: deep" if "deep" in outline else "lists no sub-topics", run.reason)
            self.assertEqual(self.written(), ("Body", [], [], []))
        prompts = len(self.tools.prompts)
        (self.engine.store.files(run) / "outline.md").write_text(self.OUTLINE)
        run = self.engine.resume(self.engine.store.load("r", "prep-7"))
        self.assertEqual((run.stands, run.current["id"], run.until), ("working", "explore-2", 4))
        self.assertFalse(any("splitting a large work item" in p[1] for p in self.tools.prompts[prompts:]))

    def finished(self):
        return self.design("### How\n\nLike so.\n\nQUEUE: hold\nVERDICT: READY\n")

    def design(self, text):
        return self.agree(self.agree(self.engine.start("r", "prep-7", self.root, "main", load("large"), self.source, preparing=True, until=2)), "design", text)

    def splitting(self, fail_on=0):
        filed, sized = [], []

        def add_part(original, blocker, title, body):
            if fail_on and len(filed) + 1 == fail_on:
                raise ToolError("Jira down")
            filed.append((original, blocker, title, body))
            return str(8 + len(filed) - 1)

        self.work_item.add_part = add_part
        self.source.estimate_choices = lambda key: ["Small (3 Days)", "X-Small (1 Day)"]
        self.source.set_estimate = lambda key, value: sized.append((key, value))
        self.work_item.label, self.work_item.queue = "ai", ["3"]
        return filed, sized

    SPLIT = "### How\n\nIn three PRs.\n\nPR: Tests on each runtime | Small (3 Days)\nPR: Pin the libraries | X-Small (1 Day)\nPR: Explain the policy\nQUEUE: 1\nVERDICT: READY\n"

    def test_a_split_work_item_takes_the_name_of_the_pr_it_builds(self):
        self.splitting()
        renamed = []
        self.work_item.retitle = lambda key, title: renamed.append((key, title))
        self.design(self.SPLIT)
        self.assertEqual(renamed, [("7", "Tests on each runtime")])

    def test_the_design_talk_agrees_how_the_work_splits_into_prs(self):
        self.agree(self.start())
        self.assertIn("exactly `PR:` and its title, then ` | ` and its size, S, M or L,", self.tools.prompts[-1][1])
        self.assertIn("exactly `OWNS:`, the PR's number, then its files, or folders ending in `/`", self.tools.prompts[-1][1])

    def test_with_an_estimate_field_each_pr_takes_one_of_its_choices(self):
        self.source.estimate_choices = lambda key: ["Small (3 Days)"]
        self.agree(self.start())
        self.assertIn("exactly `PR:` and its title, then ` | ` and its size from the choices below,", self.tools.prompts[-1][1])
        self.assertNotIn("S, M or L", self.tools.prompts[-1][1])

    def labelling(self, **splitting):
        """A split whose work items each hold their own labels, each part filed with a copy of the original's, as add_part does."""
        filed, _ = self.splitting(**splitting)
        held = {"7": ["size-l", "risk-high"]}
        add_part = self.work_item.add_part

        def copying(*args):
            key = add_part(*args)
            held[key] = list(held["7"])
            return key

        self.work_item.add_part = copying
        self.work_item.labels = lambda key: held.setdefault(key, [])
        self.work_item.tag = lambda key, label: held.setdefault(key, []).append(label)
        self.work_item.untag = lambda key, label: held[key].remove(label)
        return filed, held

    def sizes(self, held, key):
        return [label for label in held[key] if label.startswith("size-")]

    def test_a_part_is_labelled_its_own_size_and_delivery_profiles_it_by_that(self):
        _, held = self.labelling()
        self.engine.store.note("r", "prep-7", "sized", size="L", by="you", suggested="")
        self.design("### How\n\nIn two.\n\nPR: Tests\nPR: Docs | S\nQUEUE: hold\nVERDICT: READY\n")
        self.assertEqual(self.sizes(held, "8"), ["size-s"])
        self.assertIn("risk-high", held["8"])
        self.assertEqual(self.sizes(held, "7"), ["size-l"])
        with mock.patch("workshop.launch.prepare_source", return_value=self.source):
            self.assertEqual(size_of(self.engine, {}, "r", "8"), ("S", "label"))

    def test_a_part_with_no_size_or_an_unknown_one_keeps_the_copied_label(self):
        _, held = self.labelling()
        self.design("### How\n\nIn three.\n\nPR: Tests\nPR: Docs\nPR: Pins | 5\nQUEUE: hold\nVERDICT: READY\n")
        self.assertEqual((self.sizes(held, "8"), self.sizes(held, "9")), (["size-l"], ["size-l"]))

    def test_a_size_write_that_fails_resumes_and_sizes_the_part_it_filed(self):
        filed, held = self.labelling()
        tag = self.work_item.tag

        def failing(key, label):
            if label.startswith("size-"):
                raise ToolError("Jira down")
            tag(key, label)

        self.work_item.tag = failing
        run = self.design("### How\n\nIn two.\n\nPR: Tests\nPR: Docs | S\nQUEUE: hold\nVERDICT: READY\n")
        self.assertEqual(run.stands, "stop")
        self.work_item.tag = tag
        self.engine.resume(run)
        self.assertEqual((len(filed), self.sizes(held, "8")), (1, ["size-s"]))

    def test_a_part_size_the_estimate_refuses_names_its_line_and_is_set_once_fixed(self):
        filed, held = self.labelling()
        estimates = []

        def set_estimate(key, value):
            if value == "Smal":
                raise ValueError("'Smal' isn't a choice")
            estimates.append((key, value))

        self.source.set_estimate = set_estimate
        run = self.design("### How\n\nIn two.\n\nPR: Tests\nPR: Docs | Smal\nQUEUE: hold\nVERDICT: READY\n")
        self.assertEqual(run.stands, "stop")
        self.assertIn("Fix that `PR:` line in the report", run.reason)
        report = self.engine.store.files(run) / "design.md"
        report.write_text(report.read_text().replace("Smal", "Small"))
        self.engine.resume(run)
        self.assertEqual((len(filed), estimates, self.sizes(held, "8")), (1, [("8", "Small")], ["size-s"]))

    def test_an_estimate_field_with_no_choices_takes_no_part_size_and_still_labels_it(self):
        filed, held = self.labelling()
        estimates = []

        def set_estimate(key, value):
            estimates.append((key, value))
            raise ValueError(f"{value!r} isn't a choice")

        self.source.estimate_choices = lambda key: []
        self.source.set_estimate = set_estimate
        run = self.design("### How\n\nIn two.\n\nPR: Tests | S\nPR: Docs | S\nQUEUE: hold\nVERDICT: READY\n")
        self.assertNotEqual(run.stands, "stop", run.reason)
        self.assertEqual((len(filed), estimates, self.sizes(held, "8")), (1, [], ["size-s"]))

    def test_an_estimate_choice_reads_as_the_nearest_size(self):
        read = {"Small (3 Days)": "S", "X-Small (1 Day)": "S", "XS": "S", "Medium": "M", "Medium (1 Week)": "M", "Large": "L", "X-Large": "L", "XXL": "L",
                "Extra Large - a month": "L", "s": "S", "m": "M", "L": "L", "small": "S", "": "", "5": "", "Huge": "", "Small/Medium": "", "X-Medium": "", "Spike": ""}
        self.assertEqual({choice: size_named(choice) for choice in read}, read)

    def test_a_design_of_several_prs_files_a_work_item_for_each_after_the_first(self):
        filed, sized = self.splitting()
        self.lists("S-low", "M-low", "L-low")
        run = self.design(self.SPLIT)
        self.assertEqual([(original, blocker, title) for original, blocker, title, _ in filed], [("7", "7", "Pin the libraries"), ("7", "8", "Explain the policy")])
        self.assertIn('Part 2 of 3 of 7, Title. Build only PR 2, "Pin the libraries"', filed[0][3])
        self.assertEqual(sized, [("prep-7", "Small (3 Days)"), ("8", "X-Small (1 Day)")])
        self.assertNotIn("PR:", self.work_item.text)
        self.assertIn(f'{PREFIX} Split into one work item per PR. This work item builds PR 1 only, "Tests on each runtime". PR 2 is 8, PR 3 is 9. Each is blocked by the one before.', self.work_item.reports)
        self.assertEqual(run.label, "queued")
        self.assertEqual(self.work_item.tags.count("ai"), 3)
        self.assertEqual(self.engine.in_order("r", ["3", "7", "8", "9"]), ["7", "8", "9", "3"])

    def test_a_part_that_needs_none_of_the_others_has_no_blocker(self):
        filed, sized = self.splitting()
        self.design("### How\n\nIn three.\n\nPR: Tests\nPR: Docs | alone | Small (3 Days)\nPR: Pins | X-Small (1 Day)\nQUEUE: 1\nVERDICT: READY\n")
        self.assertEqual([(blocker, title) for _, blocker, title, _ in filed], [("", "Docs"), ("7", "Pins")])
        self.assertIn("starts from the base branch", filed[0][3])
        self.assertEqual(sized, [("8", "Small (3 Days)"), ("9", "X-Small (1 Day)")])
        self.assertIn("8 needs none of the others, so it starts at once.", self.work_item.reports[-1])

    def test_a_write_that_fails_part_way_resumes_without_filing_twice(self):
        filed, _ = self.splitting(fail_on=2)
        run = self.design(self.SPLIT)
        self.assertEqual(run.stands, "stop")
        self.work_item.add_part = lambda original, blocker, title, body: filed.append((original, blocker, title, body)) or "9"
        run = self.engine.resume(run)
        self.assertEqual([(blocker, title) for _, blocker, title, _ in filed], [("7", "Pin the libraries"), ("8", "Explain the policy")])
        self.assertEqual(self.engine.store.parts("r", "7"), ["8", "9"])

    def test_an_older_split_is_read_from_its_split_event(self):
        self.engine.store.note("r", "prep-7", "split", parts=["8", "9"])
        self.assertEqual(self.engine.store.parts("r", "7"), ["8", "9"])

    def test_a_work_item_an_agent_names_in_the_run_folder_is_not_taken_as_a_part(self):
        _, held = self.labelling()
        self.lists("S-low")
        self.work_item.labels = lambda key: held.setdefault(key, [])
        held["7"], held["99"] = ["size-s", "risk-low"], ["size-l", "risk-low"]
        run = self.engine.start("r", "prep-7", self.root, "main", load("large"), self.source, preparing=True, until=2)
        (self.engine.store.files(run) / "parts.json").write_text('["99"]', encoding="utf-8")
        self.agree(self.agree(run), "design", "### How\n\nIn two.\n\nPR: Tests\nPR: Docs | S\nQUEUE: 1\nVERDICT: READY\n")
        self.assertEqual((held["99"], self.engine.store.parts("r", "7")), (["size-l", "risk-low"], ["8"]))

    def refused(self, report):
        """The design talk's yes on `report`: the run, and whether it left the work item as the requirements talk did."""
        run = self.agree(self.engine.start("r", "prep-7", self.root, "main", load("large"), self.source, preparing=True, until=2))
        before = (list(self.work_item.reports), self.work_item.text)
        run = self.agree(run, "design", report)
        return run, (self.work_item.reports, self.work_item.text) == before

    def owning(self, prs, *owns):
        lines = "".join(f"PR: {name}\n" for name in prs) + "".join(f"OWNS: {line}\n" for line in owns)
        return f"### How\n\nIn parts.\n\n{lines}QUEUE: hold\nVERDICT: READY\n"

    def test_parallel_parts_that_share_a_path_stop_before_any_write(self):
        for paths, shared in ((("src/a.py", "src/a.py"), "src/a.py"), (("src/", "src/a.py"), "src/a.py")):
            with self.subTest(paths=paths):
                self.setUp()
                filed, sized = self.splitting()
                handed, _ = self.handing()
                report = self.owning(["One | Small (3 Days)", "Two | alone"], f"1 {paths[0]}", f"2 {paths[1]}")
                run, untouched = self.refused(report.replace("QUEUE:", "HANDOFF: 9 | Do B.\nQUEUE:"))
                self.assertEqual(run.stands, "stop")
                self.assertIn(f"PR 1 and PR 2 both own `{shared}`", run.reason)
                self.assertIn("drop ` | alone` from one of them, then retry", run.reason)
                self.assertEqual((filed, sized, handed, untouched), ([], [], [], True))
                self.assertEqual((self.engine.store.parts("r", "7"), (self.engine.store.files(run) / "handoffs.json").exists()), ([], False))

    def test_only_parts_that_can_run_at_once_must_not_share_a_path(self):
        chain = [part(name) for name in ("One", "Two", "Three")]
        forked = [part(name) for name in ("One", "Two | alone", "Three")]
        self.assertEqual([blocked_by(forked, n) for n in (1, 2, 3)], [0, 0, 1])
        check_overlap(chain, {1: ["x"], 2: ["y"], 3: ["x", "y"]})  # 3 waits on 1 through 2
        check_overlap(forked, {1: ["x"], 3: ["x"]})
        for pair in ((1, 2), (2, 3)):
            with self.subTest(pair=pair), self.assertRaisesRegex(Park, f"PR {pair[0]} and PR {pair[1]} both own `x`"):
                check_overlap(forked, {n: ["x"] for n in pair})

    def test_a_path_covers_only_itself_and_a_folder_what_is_under_it(self):
        two = [part("One"), part("Two | alone")]
        for first, second in (("a/b", "a/bc.py"), ("a/b/", "a/bc.py"), ("a/b", "a/b/c.py")):
            with self.subTest(first=first, second=second):
                check_overlap(two, owned_files([f" 1 {first}", f" 2 {second}"], 2))
        for first, second in (("./x.py", "x.py"), ("`x.py`,", "y.py, x.py"), ("a/b/c.py", "a/")):
            with self.subTest(first=first, second=second), self.assertRaises(Park):
                check_overlap(two, owned_files([f" 1 {first}", f" 2 {second}"], 2))
        self.assertEqual(owned_files([" 1 a.py", " 1 b/"], 2), {1: ["a.py", "b/"]})

    def test_a_malformed_owns_line_in_a_split_stops_and_names_it(self):
        for line in (" 3 a.py", " a.py", " 2", "", " 2 src/*.py", " 2 a?.py", " 2 a[1].py"):
            with self.subTest(line=line), self.assertRaises(Park) as stopped:
                owned_files([line], 2)
            self.assertIn(f"`OWNS:{line}`", str(stopped.exception))
        filed, _ = self.splitting()
        run, untouched = self.refused(self.owning(["One", "Two"], "2"))
        self.assertEqual((run.stands, filed, untouched), ("stop", [], True))

    def test_one_pr_keeps_its_owns_list_out_of_any_workstream_and_a_later_talk_drops_it(self):
        for prs in ([], ["The whole thing"]):
            with self.subTest(prs=prs):
                self.setUp()
                self.design(self.owning(prs, "1 src/a.py tests/"))
                self.assertEqual(workstreams.talked(self.engine.store, "r", "7"), ["src/a.py", "tests/"])
                self.assertEqual(workstreams.find(self.engine.store, "r/7"), ("", {}))
                self.assertNotIn("OWNS", self.work_item.text)
                self.work_item.text = "Edited by hand, with src/b.py."
                self.assertEqual(workstreams.talked(self.engine.store, "r", "7"), ["src/a.py", "tests/"])
                self.engine.store.path("r", "prep-7").unlink()
                self.design(self.owning(prs))
                self.assertEqual(workstreams.talked(self.engine.store, "r", "7"), [])

    def test_a_bad_owns_line_in_one_pr_stops_the_sign_off(self):
        for line in ("1 src/*.py", "2 a.py", "1"):
            with self.subTest(line=line):
                self.setUp()
                run, untouched = self.refused(self.owning([], line))
                self.assertEqual((run.stands, untouched), ("stop", True))
                self.assertIn(f"`OWNS: {line}`", run.reason)
                self.assertEqual(workstreams.talked(self.engine.store, "r", "7"), [])

    def test_the_design_talk_asks_one_pr_for_its_owns_line(self):
        for choices in ([], ["Small (3 Days)"]):
            with self.subTest(choices=choices):
                self.assertIn("a design of one PR too", estimating(choices))
                self.assertIn("`OWNS: 1 src/board.py` for one PR", estimating(choices))

    def test_each_parts_files_reach_its_work_item(self):
        filed, _ = self.splitting()
        self.design(self.owning(["One", "Two", "Three"], "1 a.py b/", "2 c.py"))
        self.assertIn("It plans to change `c.py`, and may find it needs other files.", filed[0][3])
        self.assertNotIn("plans to change", filed[1][3])
        self.assertIn("### Files for PR 1\n\nThe plan for this work item's own PR, not a limit: `a.py`, `b/`.", self.work_item.text)
        self.assertNotIn("OWNS", self.work_item.text)

    def test_a_split_with_files_resumes_without_filing_twice(self):
        filed, _ = self.splitting(fail_on=2)
        run = self.design(self.owning(["One", "Two", "Three"], "1 a.py", "3 a.py"))
        self.assertEqual(run.stands, "stop")
        self.work_item.add_part = lambda original, blocker, title, body: filed.append((original, blocker, title, body)) or "9"
        run = self.engine.resume(run)
        self.assertEqual([title for _, _, title, _ in filed], ["Two", "Three"])
        self.assertIn("It plans to change `a.py`", filed[1][3])

    def handing(self):
        handed, filed = [], []
        self.work_item.hand_on = lambda origin, target, what: handed.append((origin, target, what))
        self.work_item.hand_on_new = lambda origin, repo, title, what, drop, **_: filed.append((origin, repo, title, what, drop)) or "12"
        return handed, filed

    def test_work_handed_on_lands_on_the_work_item_that_takes_it(self):
        handed, filed = self.handing()
        report = "### What\n\nA thing.\n\nHANDOFF: 9 | Test the edge cases end to end.\nHANDOFF: new infra | Grant the read | Grant SELECT on both catalogs.\nVERDICT: READY\n"
        self.agree(self.start(), text=report)
        self.assertEqual(handed, [("7", "9", "Test the edge cases end to end.")])
        self.assertEqual(filed, [("7", "infra", "Grant the read", "Grant SELECT on both catalogs.", ["planned", "designed", "size-s", "size-m", "size-l", "risk-low", "risk-medium", "risk-high", "priority"])])
        self.assertNotIn("HANDOFF", self.work_item.text)
        self.assertIn("### Handed on\n\n- 9: Test the edge cases end to end.\n- 12: Grant SELECT on both catalogs.", self.work_item.text)

    def hand_on_rated(self, line, names=None, needed=True):
        self.work_item.hand_on_new = mock.Mock(return_value="12")
        self.source.names, self.engine.needs_labels_for = names or {}, lambda run: needed
        run = self.agree(self.start(), text=f"### What\n\nA.\n\n{line}\nVERDICT: READY\n")
        self.assertNotEqual(run.stands, "stop")
        return self.work_item.hand_on_new.call_args

    def test_a_new_work_item_is_filed_with_the_agreed_size_and_risk(self):
        filed = self.hand_on_rated("HANDOFF: new infra, size=M, risk=Low | Grant it | Grant a | b.", {"medium": "t-shirt-m", "low_risk": "safe"})
        self.assertEqual(filed.args[1:4], ("infra", "Grant it", "Grant a | b."))
        self.assertEqual(filed.kwargs, {"labels": ["t-shirt-m", "safe"]})

    def test_a_new_work_item_says_which_label_it_still_needs(self):
        for rating, labels, size, risk in (("", [], True, True), (", size=S", ["size-s"], False, True), (", risk=high", ["risk-high"], True, False), (", size=Huge risk=low", ["risk-low"], True, False)):
            with self.subTest(rating=rating):
                self.setUp()
                filed = self.hand_on_rated(f"HANDOFF: new{rating} | Grant it | Grant it.")
                self.assertEqual((filed.args[1], filed.kwargs["labels"]), ("", labels))
                self.assertEqual(("`size-s`, `size-m`, `size-l`" in filed.args[3], "`risk-low`, `risk-medium`, `risk-high`" in filed.args[3]), (size, risk))
                self.assertNotIn("Before work", self.work_item.text)

    def test_a_repo_that_needs_no_labels_adds_nothing_to_the_text(self):
        self.assertEqual(self.hand_on_rated("HANDOFF: new | Grant it | Grant it.", needed=False).args[3], "Grant it.")

    def test_a_size_the_estimate_offers_sets_the_field_too(self):
        self.source.estimate_choices = lambda key: ["Small (3 Days)", "L"]
        filed = self.hand_on_rated("HANDOFF: new, size=Small (3 Days), risk=low | Grant it | Grant it.")
        self.assertEqual(filed.kwargs, {"labels": ["size-s", "risk-low"], "size": "Small (3 Days)"})

    def test_each_talk_prompt_asks_for_a_size_and_a_risk_on_the_line(self):
        for name in ("interview-work-item", "write-work-item", "draft-plan", "grill-plan", "grill-design", "grill-requirements", "staged-join"):
            with self.subTest(prompt=name):
                self.setUp()
                prompt = (Path(__file__).parent.parent / "workshop" / "prompts" / f"{name}.md").read_text(encoding="utf-8")
                [example] = re.findall(r"`(HANDOFF: new, [^`]+)`", prompt)
                self.assertEqual(self.hand_on_rated(example).kwargs["labels"], ["size-m", "risk-low"])

    def test_new_with_a_comma_still_files_a_work_item(self):
        _, filed = self.handing()
        self.agree(self.start(), text="### What\n\nA.\n\nHANDOFF: new, infra | Grant the read | Grant it.\nVERDICT: READY\n")
        self.assertEqual([(repo, title) for _, repo, title, _, _ in filed], [("infra", "Grant the read")])

    def test_a_handover_to_no_work_item_stops_the_run_and_writes_nothing(self):
        handed, _ = self.handing()
        run = self.agree(self.start(), text="### What\n\nA.\n\nHANDOFF: someone else | Do B.\nVERDICT: READY\n")
        self.assertEqual((run.stands, handed, self.work_item.text), ("stop", [], "Body"))
        self.assertIn("neither a work item key nor new", run.reason)

    def test_a_handover_that_fails_part_way_resumes_without_writing_twice(self):
        handed, filed = self.handing()
        self.work_item.hand_on_new = mock.Mock(side_effect=ToolError("Jira down"))
        run = self.agree(self.start(), text="### What\n\nA.\n\nHANDOFF: 9 | Do B.\nHANDOFF: new | C | Do C.\nVERDICT: READY\n")
        self.assertEqual(run.stands, "stop")
        self.work_item.hand_on_new = lambda origin, repo, title, what, drop, **_: filed.append(title) or "12"
        self.engine.resume(run)
        self.assertEqual((len(handed), filed), (1, ["C"]))

    def stopped_at_its_handover(self):
        self.handing()
        self.work_item.hand_on = mock.Mock(side_effect=ToolError("GitHub down"))
        run = self.agree(self.engine.start("r", "prep-7", self.root, "main", load("large"), self.source, preparing=True, until=1), text="### What\n\nA.\n\nHANDOFF: 9 | Do B.\nVERDICT: READY\n")
        self.assertEqual((run.stands, self.work_item.text), ("stop", "Body"))
        self.work_item.hand_on = mock.Mock()
        return run, len(self.tools.prompts)

    def test_a_retry_after_your_yes_finishes_the_sign_off_with_no_new_talk(self):
        run, prompts = self.stopped_at_its_handover()
        run = self.engine.retry(run)
        self.assertEqual((run.stands, run.landed, self.work_item.tags), ("finished", "planned", ["planned"]), run.reason)
        self.assertIn("- 9: Do B.", self.work_item.text)
        self.work_item.hand_on.assert_called_once_with("7", "9", "Do B.")
        self.assertEqual(len(self.tools.prompts), prompts)

    def test_a_retry_with_a_note_after_your_yes_goes_back_to_the_talk(self):
        run, prompts = self.stopped_at_its_handover()
        run = self.engine.retry(run, "Leave B here.")
        self.assertEqual((run.stands, self.work_item.text), ("working", "Body"))
        self.assertGreater(len(self.tools.prompts), prompts)

    def test_a_plain_retry_while_your_note_waits_for_a_slot_never_signs_off_the_old_report(self):
        run, prompts = self.stopped_at_its_handover()
        self.engine.full = lambda: True
        run = self.engine.retry(run, "Leave B here.")
        self.assertTrue(run.queued_at)
        run = self.engine.retry(run)
        self.assertEqual((run.stands, run.queued_at, self.work_item.text), ("working", 0.0, "Body"))
        self.assertGreater(len(self.tools.prompts), prompts)

    def test_the_brief_holds_what_the_work_items_before_it_agreed(self):
        self.work_item.upstream = lambda key: [("5", "### Out of scope\n\nThe edge cases go to 7.")]
        run = self.start()
        self.assertIn("### 5\n\n### Out of scope\n\nThe edge cases go to 7.", (self.engine.store.files(run) / "work-item.md").read_text())

    ALONE = "### How\n\nIn three PRs.\n\nPR: One\nPR: Two\nPR: Three | alone\nQUEUE: hold\nVERDICT: READY\n"

    def record(self, name="r--7"):
        return self.engine.store.read(f"workstreams/{name}/record.json")

    def brief(self, key="8"):
        run = Run(repo="r", key=key, repo_path=str(self.root), base="main", pipeline=load("ticket"))
        with mock.patch.object(self.engine, "source_for", lambda _: self.source):
            self.engine._write_work_item(run)
        return (self.engine.store.files(run) / "work-item.md").read_text(encoding="utf-8")

    def test_a_split_records_the_design_and_the_work_items_in_order(self):
        self.splitting()
        self.design(self.ALONE)
        record = self.record()
        self.assertEqual(record["design"], "### How\n\nIn three PRs.")
        self.assertEqual(record["work_items"], [{"work_item": "r/7", "after": ""}, {"work_item": "r/8", "after": "r/7"}, {"work_item": "r/9", "after": ""}])
        self.assertEqual(record["log"], [])

    def test_a_split_keeps_each_parts_files_and_a_part_with_none_gets_no_key(self):
        self.splitting()
        self.design(self.owning(["One", "Two", "Three"], "1 a.py b/", "3 c.py"))
        self.assertEqual(self.record()["work_items"], [{"work_item": "r/7", "after": "", "owns": ["a.py", "b/"]}, {"work_item": "r/8", "after": "r/7"}, {"work_item": "r/9", "after": "r/8", "owns": ["c.py"]}])

    def test_a_later_talk_that_ends_in_one_pr_drops_the_files_the_split_kept(self):
        self.splitting()
        self.design(self.owning(["One", "Two"], "1 a.py", "2 b.py"))
        self.assertEqual(len([t for t in self.record()["work_items"] if t.get("owns")]), 2)
        self.agree(self.agree(self.engine.start("r", "prep-7", self.root, "main", load("large"), self.source, preparing=True, until=2, restart=True)), "design", "### How\n\nIn one PR.\n\nPR: One\nQUEUE: hold\nVERDICT: READY\n")
        self.assertEqual([t.get("owns") for t in self.record()["work_items"]], [None, None])

    def test_a_talk_that_asks_for_no_split_leaves_the_files_a_split_kept(self):
        self.splitting()
        self.design(self.owning(["One", "Two", "Three"], "1 a.py", "2 b.py", "3 c.py"))
        self.agree(self.engine.start("r", "prep-7", self.root, "main", load("large"), self.source, preparing=True, until=1, restart=True))  # the requirements talk
        self.assertEqual([t.get("owns") for t in self.record()["work_items"]], [["a.py"], ["b.py"], ["c.py"]])

    def test_a_record_that_cant_be_read_does_not_stop_a_sign_off_in_one_pr(self):
        run = self.engine.start("r", "prep-7", self.root, "main", load("large"), self.source, preparing=True, until=2)
        run = self.agree(run)
        bad = self.engine.store.root / "workstreams" / "other"
        bad.mkdir(parents=True)
        (bad / "record.json").write_text("{not json", encoding="utf-8")
        run = self.agree(run, "design", "### How\n\nIn one PR.\n\nPR: One\nQUEUE: hold\nVERDICT: READY\n")
        self.assertNotEqual(run.stands, "stop")
        self.assertTrue([e for e in self.engine.store.history() if e["type"] == "check_failed" and e["reason"].startswith("files planned")])

    def test_a_split_resumed_part_way_still_keeps_every_parts_files(self):
        self.splitting(fail_on=2)
        run = self.design(self.owning(["One", "Two", "Three"], "1 a.py", "2 b.py", "3 c.py"))
        self.assertEqual(run.stands, "stop")
        self.assertEqual(self.record().get("work_items"), None)
        self.work_item.add_part = lambda original, blocker, title, body: "9"
        self.engine.resume(run)
        self.assertEqual([t["owns"] for t in self.record()["work_items"]], [["a.py"], ["b.py"], ["c.py"]])

    def test_a_resumed_split_lists_each_work_item_once_and_keeps_the_log(self):
        self.splitting()
        self.work_item.retitle = mock.Mock(side_effect=[ToolError("Jira down"), None])
        run = self.design(self.ALONE)
        self.assertEqual(run.stands, "stop")
        entry = {"work_item": "r/8", "kind": "order", "text": "Moved."}
        self.engine.store.write("workstreams/r--7/record.json", self.record() | {"log": [entry], "budget": 1})
        self.engine.resume(run)
        record = self.record()
        self.assertEqual(([t["work_item"] for t in record["work_items"]], record["log"], record["budget"]), (["r/7", "r/8", "r/9"], [entry], 1))

    def test_a_design_with_a_secret_is_published_but_not_recorded(self):
        filed, _ = self.splitting()
        token = "ghp_" + "a1B2" * 9
        self.design(self.ALONE.replace("In three PRs.", f"Use {token} to call it."))
        self.assertNotIn(token, self.work_item.text)
        self.assertEqual((len(filed), self.record()["design"], len(self.record()["work_items"])), (2, "", 3))
        failed = [e["reason"] for e in self.engine.store.history() if e["type"] == "check_failed"]
        self.assertIn("a GitHub token", failed[-1])
        self.assertNotIn(token, failed[-1])

    def test_a_parts_brief_holds_the_design_once_and_the_originals_adds_none(self):
        self.splitting()
        self.design(self.ALONE)
        brief = self.brief()
        self.assertIn("## The design this work item comes from", brief)
        self.assertEqual(brief.count("In three PRs."), 1)
        self.assertNotIn("In three PRs.", self.brief("7"))
        self.assertIn("## The design", self.brief("prep-8"))

    def test_on_jira_a_design_the_part_already_holds_appears_once(self):
        self.splitting()
        self.design(self.ALONE)
        design = self.record()["design"]
        self.work_item.get = lambda key: WorkItem(key, "Title", f"## Design in full, from design.md\n\n{design}")
        self.work_item.upstream = lambda key: [("7", design)]
        brief = self.brief()
        self.assertEqual(brief.count("In three PRs."), 1)
        self.assertNotIn("## The design this work item comes from", brief)
        self.assertNotIn("What the work items before it agreed", brief)

    def test_what_the_record_does_not_cover_stays_agreed_upstream(self):
        self.splitting()
        self.design(self.ALONE)
        design = self.record()["design"]
        self.work_item.upstream = lambda key: [("7", f"### Plan\n\nStep one.\n\n{design}"), ("5", design)]
        brief = self.brief()
        self.assertIn("### 7\n\n### Plan\n\nStep one.\n\n### 5\n", brief)
        self.assertIn(f"### 5\n\n{design}\n", brief)

    def test_a_brief_holds_only_its_own_work_items_log_entries(self):
        self.splitting()
        self.design(self.ALONE)
        entries = [{"work_item": "r/8", "kind": "interface", "text": "Renamed it.", "pr": "https://example.test/pr/1"}, {"work_item": "r/9", "kind": "scope", "text": "Dropped."}]
        self.engine.store.write("workstreams/r--7/record.json", self.record() | {"log": entries})
        brief = self.brief()
        self.assertIn("## Changes since the design\n\n- interface: Renamed it. (https://example.test/pr/1)\n", brief)
        self.assertNotIn("Dropped.", brief)

    def stack_of_three(self):
        self.splitting()
        self.design(self.ALONE)
        work_items = [{"work_item": "r/7", "after": ""}, {"work_item": "r/8", "after": "r/7"}, {"work_item": "r/9", "after": "r/8"}]
        entries = [{"work_item": "r/8", "kind": "interface", "text": "`slug` is now `slugify`.", "pr": "https://example.test/pr/1"}, {"work_item": "r/8", "kind": "order", "text": "Land first."}, {"work_item": "r/8", "kind": "scope", "text": "Moved."}, {"work_item": "r/9", "kind": "interface", "text": "Own change."}]
        self.engine.store.write("workstreams/r--7/record.json", self.record() | {"work_items": work_items, "log": entries})

    def test_a_brief_lists_the_interface_entries_of_the_work_items_below_it_by_name(self):
        self.stack_of_three()
        brief = self.brief("9")  # no run below it: the layer under it has merged, and the record still says who it was
        self.assertIn("## Changes below it\n\nA part this work item builds on changed what this work item may rely on.\n\n- r/8, interface: `slug` is now `slugify`. (https://example.test/pr/1)\n", brief)
        self.assertIn("## Changes since the design\n\n- interface: Own change.\n", brief)
        self.assertNotIn("Land first.", brief)
        self.assertNotIn("Moved.", brief)

    def test_a_brief_shows_nothing_of_the_work_items_above_it(self):
        self.stack_of_three()
        brief = self.brief("8")
        self.assertNotIn("Own change.", brief)
        self.assertNotIn("Changes below it", brief)
        self.assertIn("- order: Land first.", brief)

    def test_a_part_alone_in_its_workstream_gets_nothing_from_a_part_it_is_not_after(self):
        self.stack_of_three()
        self.engine.store.write("workstreams/r--7/record.json", self.record() | {"work_items": [{"work_item": "r/7", "after": ""}, {"work_item": "r/8", "after": "r/7"}, {"work_item": "r/9", "after": ""}]})
        self.assertNotIn("Changes below it", self.brief("9"))

    def test_outside_a_workstream_the_brief_is_as_it_was(self):
        self.assertEqual(self.brief(), "# 8: Title\n\nBody\n")
        self.work_item.upstream = lambda key: [("5", "Edges go to 8.")]
        (self.engine.store.root / "runs" / "r--8" / "ticket.json").unlink()
        self.assertEqual(
            self.brief(),
            "# 8: Title\n\nBody\n\n## What the work items before it agreed\n\nThis work item is blocked by the work items below. Work one of them hands to this work item is in scope here.\n\n### 5\n\nEdges go to 8.\n",
        )

    def test_one_pr_files_nothing_more(self):
        filed, _ = self.splitting()
        self.design("### How\n\nLike so.\n\nPR: The whole thing\nQUEUE: hold\nVERDICT: READY\n")
        self.assertEqual(filed, [])

    def test_a_yes_to_the_queue_adds_the_label_and_its_place(self):
        self.work_item.label, self.work_item.queue = "ai", ["3", "4"]
        self.lists("S-low")
        run = self.design("### How\n\nLike so.\n\nQUEUE: 1\nVERDICT: READY\n")
        self.assertEqual((run.label, self.work_item.tags), ("queued", ["planned", "designed", "ai"]))
        self.assertEqual(self.engine.in_order("r", ["3", "4", "7"]), ["7", "3", "4"])
        self.assertNotIn("QUEUE", self.work_item.text)

    def test_not_ready_stays_out_of_the_queue(self):
        self.work_item.label, self.work_item.queue = "ai", []
        run = self.design("### How\n\nLike so.\n\nQUEUE: hold\nVERDICT: READY\n")
        self.assertEqual((run.label, self.work_item.tags), ("designed", ["planned", "designed"]))

    def held(self, answer="1", talk="design"):
        """The run after a talk's `QUEUE:` line on a work item that isn't queued."""
        self.work_item.label, self.work_item.queue = "ai", ["3"]
        self.engine.store.write("queue.json", {"r": ["3"]})
        if talk == "design":
            return self.design(f"### How\n\nLike so.\n\nQUEUE: {answer}\nVERDICT: READY\n")
        run = self.engine.start("r", "prep-7", self.root, "main", load("large"), self.source, preparing=True, at=2, until=3)
        return self.agree(run, "queue", f"QUEUE: {answer}\nVERDICT: READY\n")

    def test_a_talk_queues_only_what_the_repo_lists(self):
        rated = ("size-s", "risk-low")
        for talk in ("design", "queue"):
            for cells, labels, why in ((("S-low",), rated, ""), (("M-low",), rated, "it is S-low, which repos.r.without_me.queue leaves out"), ((), rated, "repos.r.without_me allows no queueing"), (("S-low",), ("size-s",), "it has no size or no risk"), (("S-low",), ("risk-low",), "it has no size or no risk")):
                with self.subTest(talk=talk, cells=cells, labels=labels):
                    self.setUp()
                    self.lists(*cells, labels=labels)
                    run = self.held(talk=talk)
                    self.assertEqual((run.stands, run.label, "ai" in self.work_item.tags), ("finished", "designed" if why else "queued", not why))
                    self.assertEqual(self.engine.store.read("queue.json"), {"r": ["3"] if why else ["7", "3"]})
                    if why:
                        self.assertEqual(self.tools.bodies[-1], f"It's designed, and wasn't queued: {why}. Q on its card on the Backlog queues it.")

    def test_a_refusal_names_the_command_where_there_is_no_designed_stage(self):
        self.lists("M-low")
        self.source.stages = lambda key: []
        self.held()
        self.assertEqual(self.tools.bodies[-1], "It's designed, and wasn't queued: it is S-low, which repos.r.without_me.queue leaves out. workshop queue r/7 queues it.")

    def test_a_refused_queueing_still_signs_off_the_design(self):
        self.held()
        self.assertIn("## Design\n\n### How\n\nLike so.", self.work_item.text)
        self.assertIn("designed", self.work_item.tags)

    def test_an_engine_handed_no_list_queues_nothing(self):
        self.assertEqual(self.held().label, "designed")
        self.assertNotIn("ai", self.work_item.tags)

    def test_the_list_holds_the_line_under_a_persons_own_command_too(self):
        self.engine.person = True
        self.lists("M-low")
        self.assertEqual(self.held().label, "designed")
        self.assertNotIn("ai", self.work_item.tags)

    def test_a_work_item_queued_in_a_status_the_timer_skips_moves_with_no_list(self):
        self.work_item.labelled = ["ai"]
        self.assertEqual(self.held(talk="queue").label, "queued")

    def test_a_split_is_queued_whole_or_not_at_all_each_work_item_rated_alone(self):
        for cells, queued in ((("M-medium",), False), (("S-medium", "M-medium"), True)):
            with self.subTest(cells=cells):
                self.setUp()
                _, held = self.labelling()
                self.lists(*cells)
                self.work_item.labels = lambda key: held.setdefault(key, [])
                held["7"] = ["size-s", "risk-medium"]
                self.design("### How\n\nIn two.\n\nPR: Tests\nPR: Docs | M\nQUEUE: 1\nVERDICT: READY\n")
                self.assertEqual(["ai" in held[key] for key in ("7", "8")], [queued, queued])

    def parted(self, *cells):
        """Work item 7, queued by hand, with a part, 8, filed at an earlier sign-off."""
        self.lists(*cells)
        held = {"7": ["ai", "size-s", "risk-low", "designed"], "8": ["size-m", "risk-low", "designed"]}
        self.work_item.label, self.work_item.queue = "ai", ["3", "7"]
        self.work_item.labels = lambda key: list(held[key])
        self.work_item.tag = lambda key, label: held[key].append(label)
        self.work_item.untag = lambda key, label: held[key].remove(label)
        self.engine.store.write("queue.json", {"r": ["3", "7"]})
        self.engine.store.note("r", "prep-7", "part_filed", part="8")
        return held

    def requeue(self, meanwhile=lambda: None):
        run = self.engine.start("r", "prep-7", self.root, "main", load("large"), self.source, preparing=True, at=2, until=3)
        meanwhile()
        return self.agree(run, "queue", "QUEUE: 1\nVERDICT: READY\n")

    def test_a_queued_work_item_moves_and_the_notice_names_the_parts_left_out(self):
        self.parted("S-low")
        run = self.requeue()
        self.assertEqual((run.label, self.engine.store.read("queue.json")), ("queued", {"r": ["7", "3"]}))
        self.assertEqual(self.tools.bodies[-1], "It's in the queue, but 8 was not: 8 is M-low, which repos.r.without_me.queue leaves out. Q on a card on the Backlog queues it.")

    def test_a_talk_on_a_closed_work_item_queues_none_of_its_parts(self):
        held = self.parted("S-low", "M-low")
        self.requeue(lambda: setattr(self.work_item, "closed", lambda key: key == "7"))  # no talk starts on a closed work item
        self.assertEqual(("ai" in held["8"], self.engine.store.read("queue.json")), (False, {"r": ["3", "7"]}))
        self.assertEqual(self.tools.bodies[-1], "It's designed, and wasn't queued, as it is closed or in delivery.")

    def test_a_talk_leaves_a_closed_part_out_of_the_queue(self):
        held = self.parted("S-low", "M-low")
        self.work_item.closed = lambda key: key == "8"
        self.requeue()
        self.assertEqual(("ai" in held["8"], self.engine.store.read("queue.json")), (False, {"r": ["7", "3"]}))

    def test_a_talk_whose_part_wont_move_takes_its_new_label_back(self):
        held = self.parted("S-low", "M-low")

        def move(key, to):
            if key == "8":
                raise ToolError("no such move")

        self.work_item.move = move
        self.requeue()
        self.assertEqual(["ai" in held[key] for key in ("7", "8")], [True, False])

    def test_the_talk_sees_what_is_queued(self):
        self.work_item.label, self.work_item.queue = "ai", ["3"]
        self.engine.start("r", "prep-7", self.root, "main", load("large"), self.source, preparing=True, at=2, until=3)
        self.assertIn("1. 3:", self.tools.prompts[-1][1])

    def test_the_queue_talk_is_not_asked_for_a_split(self):
        self.source.estimate_choices = lambda key: ["Small (3 Days)"]
        self.work_item.label, self.work_item.queue = "ai", ["3"]
        self.engine.start("r", "prep-7", self.root, "main", load("large"), self.source, preparing=True, at=2, until=3)
        prompt = self.tools.prompts[-1][1]
        self.assertIn("1. 3:", prompt)
        for asked in ("`PR:`", "`OWNS:`", "`ESTIMATE:`"):
            self.assertNotIn(asked, prompt)

    def queue_talk(self, answer):
        self.work_item.label, self.work_item.queue, self.work_item.tags = "ai", ["3", "7", "4"], ["ai"]
        self.work_item.labelled = ["ai"]
        self.engine.store.write("queue.json", {"r": ["3", "7", "4"]})
        run = self.engine.start("r", "prep-7", self.root, "main", load("large"), self.source, preparing=True, at=2, until=3)
        return self.agree(run, "queue", f"QUEUE: {answer}\nVERDICT: READY\n")

    def test_a_queued_work_item_can_move_to_any_place(self):
        run = self.queue_talk("3")
        self.assertEqual((run.label, self.engine.store.read("queue.json")), ("queued", {"r": ["3", "4", "7"]}))

    def test_a_queued_work_item_can_come_out_and_be_designed_again(self):
        run = self.queue_talk("out")
        self.assertEqual((run.label, self.work_item.tags), ("designed", []))
        self.assertEqual(self.engine.store.read("queue.json"), {"r": ["3", "4"]})

    def test_holding_a_queued_work_item_leaves_it_where_it_is(self):
        self.queue_talk("hold")
        self.assertEqual(self.work_item.tags, ["ai"])
        self.assertEqual(self.engine.store.read("queue.json"), {"r": ["3", "7", "4"]})

    def test_leaving_the_queue_talk_holds(self):
        self.work_item.label, self.work_item.queue, self.work_item.tags = "ai", ["3", "7"], ["ai"]
        self.engine.store.write("queue.json", {"r": ["3", "7"]})
        run = self.engine.start("r", "prep-7", self.root, "main", load("large"), self.source, preparing=True, at=2, until=3)
        self.tools.statuses.pop(run.step_agent, None)
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.your_turn, self.work_item.tags), ("finished", False, ["ai"]))
        self.assertEqual(self.engine.store.read("queue.json"), {"r": ["3", "7"]})

    def test_leaving_a_design_talk_still_stops(self):
        run = self.engine.start("r", "prep-7", self.root, "main", load("large"), self.source, preparing=True, at=1, until=2)
        self.tools.statuses.pop(run.step_agent, None)
        run = self.engine.advance(run)
        self.assertEqual(run.stands, "stop")

    def test_the_last_go_ends_the_run_with_no_pr(self):
        run = self.finished()
        self.assertEqual((run.stands, run.landed, run.pr), ("finished", "designed", ""))
        self.assertEqual(self.work_item.tags, ["planned", "designed"])
        self.assertIn("## Design\n\n### How", self.work_item.text)
        self.assertEqual(self.tools.reviews, [])
        self.assertFalse([r for r in self.work_item.reports if "Draft PR" in r])

    def test_one_stage_ends_as_that_stage(self):
        run = self.engine.start("r", "prep-7", self.root, "main", load("large"), self.source, preparing=True, until=1)
        run = self.agree(run)
        self.assertEqual((run.stands, run.label, run.worktree), ("finished", "planned", ""))
        self.assertIn("Workshop: prep-7 planned", self.tools.notes)
        self.assertEqual(self.tools.boards, [self.tools.closed_workspaces[-1]])

    def test_the_end_takes_the_checkout(self):
        run = self.finished()
        self.assertEqual((len(self.tools.removed), run.worktree), (1, ""))

    def test_a_work_item_past_requirements_starts_at_design(self):
        run = self.start(at=1)
        self.assertEqual(run.current["id"], "interview-work-item-design")

    def test_you_can_drop_it_mid_talk(self):
        self.tools.ahead_count = 0  # a talk commits nothing
        run = self.start()
        self.tools.statuses[run.step_agent] = "idle"
        run = self.engine.drop(self.engine.advance(run), "Not worth it")
        self.assertEqual((run.landed, len(self.tools.removed)), ("dropped", 1))

class RestartOnAStack(Case):
    """A restart that brings a PR below the run moves its branch onto that PR, while the branch holds nothing of its own."""

    def setUp(self):
        super().setUp()
        self.engine.save(Run(repo="repo", key="DE-0", repo_path=str(self.root), base="main", pipeline=to_draft(), branch="workshop/de-0", pr="https://example.test/pr/0", stands="finished"))
        self.tools.tips = {"workshop/de-0": "abc123"}  # the PR below stays put, so the first restack moves nothing
        self.tools.ancestor = False

    def restart(self, below="DE-0"):
        return self.engine.start("repo", "DE-1", self.root, "workshop/de-0" if below else "main", to_draft(), self.source, restart=True, below=below)

    def test_a_branch_with_nothing_of_its_own_moves_onto_the_pr_below(self):
        self.start()
        run = self.restart()
        self.assertEqual((self.tools.counted_since, self.tools.reset, run.base, run.below_head), ("origin/main", ["workshop/de-0"], "workshop/de-0", "abc123"))
        self.assertIn("the branch of DE-0", (self.kept() / "work-item.md").read_text(encoding="utf-8"))

    def test_a_branch_with_commits_of_its_own_stays_where_it_is(self):
        self.start()
        self.tools.own = 2
        with self.assertRaisesRegex(Park, "commits of its own on main"):
            self.restart()
        self.assertEqual((self.source.claimed, self.engine.store.load("repo", "DE-1").base), (["DE-1"], "main"))
        self.assertFalse(hasattr(self.tools, "reset"))

    def test_a_branch_already_on_the_pr_below_stays_put(self):
        self.start()
        self.tools.own, self.tools.ancestor = 2, True
        self.assertEqual(self.restart().below_head, "abc123")
        self.assertFalse(hasattr(self.tools, "reset"))

    def test_the_same_pr_below_keeps_where_the_branch_sits_on_it(self):
        run = self.engine.start("repo", "DE-1", self.root, "workshop/de-0", to_draft(), self.source, below="DE-0")
        run.below_head = "kept"
        self.engine.save(run)
        self.tools.tips = {"workshop/de-0": "new"}
        self.restart()
        self.assertEqual(self.tools.moved, [("workshop/de-0", "kept")])
        self.assertFalse(hasattr(self.tools, "reset"))

    def test_a_restart_with_no_pr_below_leaves_the_branch_alone(self):
        self.start()
        self.restart(below="")
        self.assertFalse(hasattr(self.tools, "reset"))

if __name__ == "__main__":
    unittest.main()
