import isolation  # noqa: F401
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine import Engine, Park  # noqa: E402
from workshop.features import status  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.sources import Comment, WorkItem  # noqa: E402
from workshop.store import Run  # noqa: E402
from workshop.tick import check_work_items  # noqa: E402
from fakes import Case, acted, to_draft  # noqa: E402


class Concluding(Case):
    writes_notes = True

    def held_after_rounds(self):
        run = self.to_verify()
        for attempt in (1, 2):
            run = self.finish_agent(run, f"ws-fd420d-de-1-ai-review-{attempt}", "ai-review", "VERDICT: CHANGES_NEEDED\n")
            run = self.finish_agent(run, run.step_agent, "build")
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-3", "ai-review", "VERDICT: CHANGES_NEEDED\n")
        self.assertEqual((run.stands, run.current["id"]), ("stop", "ai-review"))
        return run

    def test_a_talk_opens_beside_the_stopped_run_and_leaves_it_stopped(self):
        run = self.held_after_rounds()
        self.assertEqual(self.engine.talk(run), "p2")
        pane, files, text = self.tools.talks[-1]
        self.assertIn(str(files / "ai-review.md"), text)
        self.assertIn("Don't commit, push or post", text)
        self.assertEqual(self.tools.focused, "p2")
        self.assertEqual(self.engine.store.load(run.repo, run.key).stands, "stop")

    def test_a_talk_without_its_workspace_opens_one(self):
        run = self.held_after_rounds()
        self.tools.lost.add(run.pane)
        self.assertEqual(self.engine.talk(run), "w9:p1")

    def test_a_running_run_has_nothing_to_talk_through(self):
        with self.assertRaises(Park):
            self.engine.talk(self.to_verify())

    def test_retry_with_guidance_gets_fresh_rounds_and_the_note_is_kept(self):
        run = self.engine.retry(self.held_after_rounds(), "Use v2")
        self.assertEqual(run.stands, "working")
        self.assertNotIn("ai-review", run.loops)
        self.assertIn("A: Use v2", (self.kept() / "answers.md").read_text(encoding="utf-8"))
        self.assertIn("[ai] Retrying ai-review. Use v2", self.source.reports)
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-4", "ai-review", "VERDICT: CHANGES_NEEDED\n")
        self.assertEqual((run.stands, run.current["id"]), ("working", "build"))

    def test_retry_without_a_note_runs_the_step_again(self):
        run = self.engine.retry(self.held_after_rounds())
        self.assertEqual((run.stands, run.phase), ("working", "prompted"))

    def test_pass_moves_on_past_a_reviewer(self):
        run = self.engine.accept(self.held_after_rounds(), "Fine by me")
        self.assertEqual(run.stands, "finished")
        self.assertIn("[ai] Passed ai-review by hand. Fine by me", self.source.reports)

    def test_pass_refuses_a_gate(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", load("gated"), self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        with self.assertRaisesRegex(KeyError, "no stopped step"):
            self.engine.accept(run)

    def test_drop_ends_the_run_and_keeps_it_on_record(self):
        run = self.engine.drop(self.held_after_rounds(), "Not needed")
        self.assertEqual((run.stands, run.landed, run.reason, run.blocked_at, self.source.moves[-1]), ("finished", "dropped", "Not needed", 0.0, "dropped"))
        self.assertIn("[ai] Dropped. Not needed", self.source.reports)

    def test_a_running_run_cant_be_concluded(self):
        run = self.start()
        for action in (self.engine.retry, self.engine.accept, self.engine.drop):
            with self.assertRaisesRegex(KeyError, "isn't stopped"):
                action(run)

    def test_my_work_item_comment_can_drop_and_pass(self):
        run = self.held_after_rounds()
        self.source.said = [Comment(run.blocked_at + 1, True, "me", "/ai drop No longer needed")]
        self.assertEqual(self.engine.unblock(run).landed, "dropped")

    def test_someone_elses_command_does_nothing(self):
        run = self.held_after_rounds()
        self.source.said = [Comment(run.blocked_at + 1, False, "them", "/ai drop now")]
        self.assertEqual(self.engine.unblock(run).stands, "stop")

    def test_closing_the_work_item_drops_a_stopped_run(self):
        run = self.held_after_rounds()
        self.source.is_closed = True
        self.assertEqual(self.engine.unblock(run).landed, "dropped")

    def gate(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", load("gated"), self.source)
        return self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")

    def test_a_command_can_put_its_note_on_the_next_line(self):
        self.assertEqual(self.engine._work_item_action("/ai drop\nNo longer needed"), ("drop", "No longer needed"))

    def test_gate_decisions_leave_a_record_on_the_work_item(self):
        self.engine.approve(self.gate())
        self.assertIn("[ai] Approved.", self.source.reports)

    def test_a_gate_can_be_dropped(self):
        self.assertEqual(self.engine.drop(self.gate()).landed, "dropped")

    def test_the_command_follows_the_prefix(self):
        engine = Engine(self.tools, self.engine.store, lambda run: self.source, self.throttle, lambda: self.now, "[bot]")
        self.assertEqual(engine.command, "/bot")

class Resume(Case):
    def test_a_new_process_carries_on_from_the_saved_state(self):
        self.to_verify()
        self.engine = self.fresh_engine()
        run = self.engine.store.find("DE-1")
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        self.assertEqual(run.stands, "finished")
        self.assertEqual(self.tools.worktrees, 1)

    def test_a_failed_commit_stops_and_resume_finishes_without_rerunning_agents(self):
        self.tools.commit_fails = True
        run = self.to_verify()
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        self.assertEqual(run.stands, "stop")
        self.assertIn("empty ident name", run.reason)
        prompts = len(self.tools.prompts)
        self.tools.commit_fails = False
        run = self.engine.resume(run)
        self.assertEqual(run.stands, "finished")
        self.assertEqual(len([p for p in self.tools.prompts if "your-review" not in p[1]]), prompts)

    def test_a_resume_moves_the_work_item_back_from_blocked(self):
        self.tools.commit_fails = True
        run = self.to_verify()
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        self.assertEqual(self.source.moves[-1], "blocked")
        self.tools.commit_fails = False
        moves = len(self.source.moves)
        self.engine.resume(run)
        self.assertEqual(self.source.moves[moves], "working")

    def test_resume_doesnt_open_a_second_pr(self):
        self.tools.pr = "https://example.test/pr/9"
        run = self.to_verify()
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        self.assertEqual(self.tools.created, 0)
        self.assertEqual(run.pr, "https://example.test/pr/9")

    def test_resume_checks_a_live_agent_instead_of_prompting_it_again(self):
        run = self.start()
        run.stands, run.reason = "stop", "herdr not found"
        prompts = len(self.tools.prompts)
        (self.kept() / "tasks.md").write_text("VERDICT: READY\n", encoding="utf-8")
        self.tools.statuses["ws-fd420d-de-1"] = "idle"
        run = self.engine.resume(run)
        self.assertEqual(run.current["id"], "build")
        self.assertEqual(len(self.tools.prompts), prompts + 1)
        self.assertNotIn("`work-item.md`", self.tools.prompts[-1][1])

    def test_resume_starts_the_step_again_when_its_agent_has_gone(self):
        run = self.start()
        run.stands = "stop"
        self.tools.statuses.pop("ws-fd420d-de-1")
        run = self.engine.resume(run)
        self.assertEqual(self.tools.started.count("ws-fd420d-de-1"), 2)

    def test_a_step_started_again_opens_a_new_pane_when_you_closed_its_own(self):
        run = self.start()
        run.stands, run.pane = "stop", "w9:pW"
        self.tools.lost = {"w9:pW"}
        self.tools.statuses.pop("ws-fd420d-de-1")
        run = self.engine.resume(run)
        self.assertEqual(run.pane, "p1")

    def test_a_new_pane_for_a_shared_checkout_leaves_the_pane_of_the_other_run_alone(self):
        run = self.start()
        self.engine.store.save(Run(repo=run.repo, key="DE-9", repo_path=run.repo_path, base="main", pipeline=run.pipeline, worktree=run.worktree, pane="p1", stands="finished"))
        run.stands, run.pane = "stop", "w9:pW"
        self.tools.lost = {"w9:pW"}
        self.tools.statuses.pop("ws-fd420d-de-1")
        run = self.engine.resume(run)
        self.assertEqual(run.pane, "p2")

    def test_a_pane_another_run_holds_is_no_pane_for_this_one(self):
        run = self.start()
        self.engine.store.save(Run(repo=run.repo, key="DE-9", repo_path=run.repo_path, base="main", pipeline=run.pipeline, worktree=run.worktree, pane="p1", stands="finished"))
        run.stands = "stop"
        self.tools.statuses.pop("ws-fd420d-de-1")
        run = self.engine.resume(run)
        self.assertEqual(run.pane, "p2")

    def test_a_read_only_breach_reruns_the_step_on_resume(self):
        self.tools.changed = [" M src/a.py"]
        run = self.start()
        self.tools.changed = ["MM src/a.py"]
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.tools.changed = [" M src/a.py"]
        prompts = len(self.tools.prompts)
        run = self.engine.resume(run)
        self.assertEqual(len(self.tools.prompts), prompts + 1)
        self.assertEqual(run.current["id"], "tasks")

    def test_only_a_held_run_can_be_resumed(self):
        with self.assertRaises(KeyError):
            self.engine.resume(self.start())

class Interventions(Case):
    def gate(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", load("gated"), self.source)
        return self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")

    def asked(self):
        run = self.start()
        (self.kept() / "ask.md").write_text("Ask: Which API?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        self.tools.statuses["ws-fd420d-de-1"] = "idle"
        return self.engine.advance(run)

    def held(self):
        return self.park_gone(self.start())

    def delivered(self):
        return self.finish_agent(self.to_verify(), "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")

    def test_a_plain_start_is_none(self):
        self.start()
        self.assertEqual(acted(self.engine), [])

    def test_override_and_restart_count_one_each(self):
        self.start()
        self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, override=True, restart=True)
        self.assertEqual(acted(self.engine), [("over-cap", ""), ("restart", "")])

    def test_a_restart_mid_step_stops_its_agent_and_clears_the_old_attempt(self):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertTrue(run.step_pane)
        (self.kept() / "ask.md").write_text("Ask: Stale?\n", encoding="utf-8")
        (self.kept() / "hidden-tests").mkdir()
        (self.kept() / "hidden-tests" / "manifest.json").write_text("{}", encoding="utf-8")
        (self.kept() / "answers.md").write_text("A: keep", encoding="utf-8")
        again = self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, restart=True)
        self.assertIn(run.step_pane, self.tools.closed)
        self.assertNotIn(again.step_pane, (run.step_pane,))
        for gone in ("ask.md", "tasks.md", "hidden-tests/manifest.json"):
            self.assertFalse((self.kept() / gone).exists(), gone)
        self.assertTrue((self.kept() / "hidden-tests" / "earlier" / "1" / "manifest.json").exists())
        self.assertTrue((self.kept() / "tasks-1.md").exists())
        self.assertTrue((self.kept() / "answers.md").exists())
        self.assertEqual((again.stands, again.current["id"]), ("working", "tasks"))

    def test_each_gate_answer_names_the_gate_it_was_given_at(self):
        for what, args in (("approve", ()), ("reject", ("No",)), ("drop", ())):
            self.setUp()
            getattr(self.engine, what)(self.gate(), *args)
            self.assertEqual(acted(self.engine), [(what, "approve")])

    def test_retrying_a_rejected_gate_counts(self):
        run = self.gate()
        run.current.pop("then", None)  # with nowhere to send it back, a rejection stops the run at the gate
        self.engine.retry(self.engine.reject(run, "No"))
        self.assertEqual(acted(self.engine), [("reject", "approve"), ("retry", "approve")])
        self.assertEqual(self.engine.store.history()[-1]["held_as"], "wait")  # so your next answer's wait is timed

    def test_logged_before_the_run_moves_on_to_its_next_stop(self):
        self.engine.reject(self.gate(), "No")
        seen = [e["type"] for e in self.engine.store.history()]
        self.assertLess(seen.index("intervened"), seen.index("rejected"))

    def test_a_refused_action_is_none(self):
        run = self.start()
        for action in (self.engine.approve, self.engine.retry, self.engine.accept, self.engine.drop, lambda run: self.engine.resume(run, person=True), lambda run: self.engine.answer(run, "x"), lambda run: self.engine.reject(run, "x")):
            with self.assertRaises(KeyError):
                action(run)
        with self.assertRaises(Park):
            self.engine.talk(run)
        self.assertEqual(acted(self.engine), [])

    def test_answer_pass_resume_and_talk(self):
        for what, method, args in (("answer", "answer", ("v2",)), ("override", "accept", ()), ("resume", "resume", ()), ("talk", "talk", ())):
            self.setUp()
            run = self.held()
            getattr(self.engine, method)(run, *args, **({"person": True} if method == "resume" else {}))
            self.assertEqual(acted(self.engine), [(what, "tasks")])

    def test_a_retry_with_a_note_or_without_is_one(self):
        for note in ("Use v2", ""):
            self.setUp()
            self.engine.retry(self.held(), note)
            self.assertEqual(acted(self.engine), [("retry", "tasks")])

    def test_an_answer_in_the_pane(self):
        run = self.asked()
        self.engine.answered_in_pane(run)
        self.assertEqual(acted(self.engine), [])
        (self.kept() / "ask.md").unlink()
        self.engine.answered_in_pane(run)
        self.assertEqual(acted(self.engine), [("answer", "tasks")])

    def test_your_comment_counts_once_whatever_it_does(self):
        for stop, text, what in ((self.asked, "Use v2", "answer"), (self.held, "Try again", "answer"), (self.held, "/ai retry Use v2", "retry"), (self.held, "/ai override", "override"), (self.held, "/ai drop", "drop")):
            self.setUp()
            run = stop()
            self.source.said = [Comment(run.blocked_at + 1, True, "me", text)]
            self.engine.unblock(run)
            self.assertEqual(acted(self.engine), [(what, "tasks")], text)

    def test_a_resume_from_a_comment_on_a_stopped_command_counts_once(self):
        run = self.held()
        run.pipeline["steps"][0]["kind"] = "command"
        self.source.said = [Comment(run.blocked_at + 1, True, "me", "Try again")]
        self.engine.unblock(run)
        self.assertEqual(acted(self.engine), [("answer", "tasks")])

    def test_a_closed_work_items_drop_is_none(self):
        run = self.held()
        self.source.is_closed = True
        self.engine.unblock(run)
        self.assertEqual(acted(self.engine), [])

    def test_your_review_counts_once_each_handover(self):
        run = self.delivered()
        self.assertEqual(acted(self.engine), [])  # the hunk workshop opened itself
        self.engine.your_review(run)
        self.engine.your_review(self.engine.store.load(run.repo, run.key))
        self.engine.push_fixes(run)
        self.engine.ready(run)
        self.assertEqual(acted(self.engine), [("your-review", "")])
        (self.kept() / "rework.md").write_text("Rename x to y.", encoding="utf-8")
        run = self.engine.rework(run)
        run = self.finish_agent(run, run.step_agent, "build")
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-2", "ai-review", "VERDICT: PASS\n")
        self.assertEqual(acted(self.engine), [("your-review", "")])
        self.engine.your_review(run)
        self.assertEqual(acted(self.engine), [("your-review", "")] * 2)

    def test_your_look_at_a_run_saved_before_the_rename_isnt_counted_again(self):
        run = self.delivered()
        path = self.engine.store.path(run.repo, run.key)
        saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertIs(saved["self_reviewed"], False)
        path.write_text(json.dumps(saved | {"self_reviewed": True}), encoding="utf-8")
        self.engine.your_review(self.engine.store.load(run.repo, run.key))
        self.assertEqual(acted(self.engine), [])

    def test_a_rework_or_a_send_back_from_your_review_counts_one_round(self):
        for act in (lambda run: self.engine.rework(run), lambda run: self.engine.reject(run, "No", to="build")):
            self.setUp()
            run = self.delivered()
            (self.kept() / "rework.md").write_text("Rename x to y.", encoding="utf-8")
            self.assertEqual(act(run).rounds, 1)

    def test_a_push_or_a_rework_is_a_your_review_you_opened_another_way(self):
        for method in ("push_fixes", "rework"):
            self.setUp()
            run = self.delivered()
            (self.kept() / "rework.md").write_text("Rename x to y.", encoding="utf-8")
            getattr(self.engine, method)(run)
            self.assertEqual(acted(self.engine), [("your-review", "")])

PANE_OFFER = "Auto mode works better when it knows your environment. Takes about a minute.\n\n❯ 1. Yes\n  2. Not now\n  3. Don't show again\n\nEnter to select · Esc to cancel\n\n❯\n  auto mode on"
FACTS = {"repo", "key", "label", "state", "held_as", "reason", "held", "pr", "landed", "outcome", "outcome_text", "branch", "worktree", "begun", "your_turn", "waits_on", "held_since", "hold_reason", "unread_note", "step", "files", "why", "next", "report", "choices", "left_alone", "passed_lines", "left_out", "design_note", "own_rework", "second_check_waits", "pane", "agent", "step_pane", "step_agent", "events", "cost"}


class FinishedRuns(Case):
    """Each run is saved straight to the store, as the real ones were, so `blocked_at` stays set."""

    def stale(self, **fields):
        run = self.start()
        for name, value in ({"state": "finished", "blocked_at": 1.0, "pr": "https://example.test/pr/9"} | fields).items():
            setattr(run, name, value)
        self.engine.store.save(run)
        self.source.is_closed, self.source.closed_asked = True, 0
        return run

    def two_ticks(self, run):
        with mock.patch.object(self.source, "comments", wraps=self.source.comments) as comments:
            check_work_items(self.engine)
            check_work_items(self.engine)
        failed = [e["reason"] for e in self.engine.store.events(run) if e["type"] == "check_failed"]
        return failed, self.source.closed_asked, comments.call_count

    def test_a_merged_run_is_asked_for_nothing(self):
        self.assertEqual(self.two_ticks(self.stale(landed="merged")), ([], 0, 0))

    def test_an_ended_reply_run_whose_pr_closed_is_asked_for_nothing(self):
        self.tools.pr = {"state": "CLOSED", "headRefOid": "one"}
        run = self.stale(replying=True, replied=True)
        self.assertEqual(self.two_ticks(run), ([], 0, 0))
        self.assertEqual(self.engine.store.load(run.repo, run.key).landed, "closed")

    def test_a_done_run_not_yet_landed_is_followed_to_its_merge(self):
        self.tools.pr = {"state": "MERGED", "headRefOid": "one", "mergeCommit": {"oid": "abc"}}
        run = self.stale()
        self.assertEqual(self.two_ticks(run), ([], 0, 0))
        self.assertEqual(self.engine.store.load(run.repo, run.key).landed, "merged")

    def test_a_running_run_with_a_stale_mark_reads_no_work_item(self):
        self.assertEqual(self.two_ticks(self.stale(stands="working")), ([], 0, 0))

    def test_a_closed_work_item_still_drops_a_timed_wait_and_a_queued_answer(self):
        for waiting in ({"wake_at": 1e12}, {"queued_at": 1.0}):
            with self.subTest(**waiting):
                run = self.stale(stands="working", **waiting)
                check_work_items(self.engine)
                self.assertEqual(self.engine.store.load(run.repo, run.key).landed, "dropped")
                self.engine.store.path(run.repo, run.key).unlink()

    def stopped(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", load("gated"), self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run.blocked_at = 1.0  # as one carried from an earlier stop
        self.engine.store.save(run)
        return run

    def test_approve_leaves_no_blocked_mark(self):
        run = self.engine.approve(self.stopped())
        self.assertEqual((run.stands == "stop", self.engine.store.load(run.repo, run.key).blocked_at), (False, 0.0))

    def test_a_send_back_leaves_no_blocked_mark(self):
        run = self.engine.reject(self.stopped(), "Again", to="tasks")
        self.assertEqual((run.stands, self.engine.store.load(run.repo, run.key).blocked_at), ("working", 0.0))


class PlanningAgain(Case):
    """`start --restart`, and `rethink` on a run with a plan and no commit."""

    def work_item(self, context="", word="Cut"):
        self.source.get = lambda key: WorkItem(key, f"{word} title", f"{word} body", context=context)

    def read(self, name):
        return (self.kept() / name).read_text(encoding="utf-8")

    def planned(self):
        return self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")

    def gate(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", load("gated"), self.source)
        return self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")

    def agent_at_work(self):
        """The run's own agent is mid-turn in p1, and gone once that pane closes."""
        self.tools.at_work.add("p1")
        close = self.tools.close_pane

        def closed(pane):
            close(pane)
            if pane == "p1":
                self.tools.at_work.discard(pane)
                self.tools.statuses.pop("ws-fd420d-de-1", None)

        self.tools.close_pane = closed

    def restart(self):
        return self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, restart=True)

    def assert_planning_afresh(self, run):
        self.assertEqual((run.stands, run.current["id"], run.phase), ("working", "tasks", "prompted"))
        self.assertIn("# DE-1: Cut title\n\nCut body", self.read("work-item.md"))
        self.assertIn("plan afresh", self.tools.prompts[-1][1])
        self.assertFalse((self.kept() / "tasks.md").exists())

    def test_a_restart_plans_from_the_work_item_as_it_reads_now(self):
        self.work_item("Old comment", "Old")
        self.planned()
        (self.kept() / "answers.md").write_text("A: keep", encoding="utf-8")
        self.work_item("New comment")
        self.agent_at_work()
        started = len(self.tools.started)
        self.assert_planning_afresh(self.restart())
        self.assertIn("p1", self.tools.closed)
        self.assertEqual(self.tools.started[started:], ["ws-fd420d-de-1"])
        self.assertIn("New comment", self.read("context.md"))
        self.assertNotIn("Old comment", self.read("context.md"))
        self.assertEqual(self.read("answers.md"), "A: keep")

    def test_a_restart_drops_comments_that_have_all_gone(self):
        self.work_item("Old comment", "Old")
        self.planned()
        self.work_item()
        self.restart()
        self.assertFalse((self.kept() / "context.md").exists())

    def test_the_line_about_planning_again_ends_with_the_plan(self):
        self.planned()
        run = self.restart()
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertFalse(run.replan)
        self.assertNotIn("plan afresh", self.tools.prompts[-1][1])

    def test_a_work_item_that_cant_be_read_leaves_the_old_run(self):
        run = self.planned()
        brief, claimed = self.read("work-item.md"), len(self.source.claimed)

        def unread(key):
            raise ToolError("no answer")

        self.source.get = unread
        for act in (self.restart, lambda: self.engine.rethink(run)):
            with self.assertRaises(ToolError):
                act()
        kept = self.engine.store.load(run.repo, run.key)
        self.assertEqual((kept.current["id"], kept.step_pane, self.read("work-item.md")), ("build", run.step_pane, brief))
        self.assertEqual((len(self.source.claimed), self.tools.closed), (claimed, []))
        self.assertTrue((self.kept() / "tasks.md").exists())

    def test_rethink_sends_a_running_build_back_to_tasks(self):
        self.work_item("Old comment", "Old")
        run = self.planned()
        self.work_item()
        self.agent_at_work()
        started = len(self.tools.started)
        builder = run.step_pane
        again = self.engine.rethink(run, "The plan is too big")
        self.assert_planning_afresh(again)
        self.assertIn(builder, self.tools.closed)
        self.assertIn("p1", self.tools.closed)
        self.assertEqual(self.tools.started[started:], ["ws-fd420d-de-1"])
        self.assertIn("feedback.md", self.tools.prompts[-1][1])
        self.assertIn("The plan is too big", self.read("feedback.md"))
        self.assertTrue((self.kept() / "stale-1.tasks.md").exists())
        self.assertFalse((self.kept() / "context.md").exists())
        self.assertEqual(acted(self.engine), [("rethink", "build")])

    def test_rethink_stops_on_a_tag_before_anything_changes(self):
        run = self.planned()
        self.tools.shadow = "The clone has a tag named `origin/main`"
        with self.assertRaisesRegex(ToolError, "tag named"):
            self.engine.rethink(run)
        kept = self.engine.store.load(run.repo, run.key)
        self.assertEqual((kept.stands, kept.current["id"]), (run.stands, "build"))
        self.assertTrue((self.kept() / "tasks.md").exists())

    def test_rethink_without_a_note_points_at_none(self):
        self.engine.rethink(self.planned())
        self.assertNotIn("feedback.md", self.tools.prompts[-1][1])

    def test_rethink_while_the_planner_has_written_its_plan(self):
        run = self.start()
        (self.kept() / "tasks.md").write_text("Too big", encoding="utf-8")
        self.work_item()
        self.agent_at_work()
        self.assert_planning_afresh(self.engine.rethink(run))

    def test_rethink_ends_a_hold(self):
        def on_files(run):
            run.stands, run.waits_on, run.wake_at, run.held_since, run.files_due = "working", "DE-2", self.now + 60, self.now, True

        def queued(run):
            run.queued_at, run.queued_prompt = self.now, "Go on"

        def later(run):
            run.stands, run.wake_at = "working", self.now + 60

        def held(run):
            run.stands, run.reason = "stop", "It broke"

        for hold in (None, on_files, queued, later, held):
            with self.subTest(hold and hold.__name__):
                self.setUp()
                run = self.gate()
                if hold:
                    hold(run)
                    self.engine.save(run)
                self.work_item()
                self.agent_at_work()
                again = self.engine.rethink(run, "Cut it")
                self.assert_planning_afresh(again)
                self.assertEqual((again.waits_on, again.wake_at, again.queued_at, again.files_due), ("", 0.0, 0.0, False))

    def test_rethink_refuses_a_run_with_a_commit(self):
        run = self.planned()
        brief, prompts = self.read("work-item.md"), len(self.tools.prompts)
        self.work_item()
        self.tools.own = 1
        with self.assertRaisesRegex(KeyError, "has commits"):
            self.engine.rethink(run)
        self.assertEqual((run.current["id"], self.read("work-item.md"), len(self.tools.prompts), self.tools.closed), ("build", brief, prompts, []))
        self.assertTrue((self.kept() / "tasks.md").exists())

    def test_rethink_refuses_a_pipeline_with_no_tasks_step(self):
        run = self.planned()
        run.pipeline["steps"] = [s for s in run.pipeline["steps"] if s["id"] != "tasks"]
        run.step = 0
        with self.assertRaisesRegex(KeyError, "no plan"):
            self.engine.rethink(run)


class QueuedEntry(Case):
    """`workshop drop` on a finished talk labelled `queued`."""

    def setUp(self):
        super().setUp()
        self.queue, self.source.is_closed = [], True  # the work item has merged
        self.source.queued = lambda: self.queue
        run = Run("repo", "prep-DE-1", str(self.root), "main", {"name": "large", "steps": []}, stands="finished", landed="queued", preparing=True)
        self.engine.save(run)
        (self.engine.store.files(run) / "design.md").write_text("agreed", encoding="utf-8")

    def drop(self):
        return self.engine.drop(self.engine.store.load("repo", "prep-DE-1"))

    def listed(self, as_json):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status.show_status(self.engine, {"repos": {}}, as_json)
        return "prep-DE-1" in out.getvalue()

    def test_it_leaves_status_and_writes_nothing_but_keeps_its_files(self):
        self.assertEqual((self.listed(False), self.listed(True)), (True, True))
        run = self.drop()
        self.assertEqual((self.listed(False), self.listed(True)), (False, False))
        self.assertEqual((self.source.reports, self.source.moves, self.source.finished), ([], [], []))
        self.assertEqual((self.engine.store.files(run) / "design.md").read_text(encoding="utf-8"), "agreed")
        self.assertEqual(self.engine.store.load("repo", "prep-DE-1").landed, "queued")
        self.assertNotIn("still in the queue", self.engine.explain(run))
        with self.assertRaisesRegex(KeyError, "isn't stopped"):
            self.drop()

    def test_a_split_work_item_stays_in_the_queue_with_its_parts_and_it_says_so(self):
        self.queue = ["DE-1", "DE-2", "DE-3"]
        self.engine.store.event(self.engine.store.load("repo", "prep-DE-1"), "split", parts=["DE-2", "DE-3"])
        run = self.drop()
        self.assertIn("still in the queue", self.engine.explain(run))
        self.assertEqual(self.queue, ["DE-1", "DE-2", "DE-3"])
        self.assertEqual(self.engine.store.parts("repo", "DE-1"), ["DE-2", "DE-3"])

    def test_a_queue_that_cannot_be_read_is_said(self):
        self.source.queued = mock.Mock(side_effect=ToolError("no answer"))
        self.assertIn("can't be read", self.engine.explain(self.drop()))


class DialogOnPrompt(Interventions):
    BLOCKED = 'herdr agent failed: {"error":{"code":"agent_blocked"}}'
    DIALOG = "You already have | auto-mode | entries | 1. Add to them | (keeps | 2. Start fresh | (replaces | the | environment | section) | 3. Cancel"

    def test_a_failed_answer_at_the_dialog_stops_naming_it(self):
        run = self.asked()
        self.tools.prompt_fails, self.tools.screens[run.pane] = self.BLOCKED, self.DIALOG
        run = self.engine.answer(run, "v2")
        self.assertEqual(run.stands, "stop")
        self.assertIn("auto-mode settings dialog", run.reason)
        self.assertIn("esc", run.reason)

    def test_a_failed_retry_at_the_dialog_stops_naming_it(self):
        run = self.held()
        self.tools.prompt_fails, self.tools.screens[run.pane] = "herdr agent failed: timeout", self.DIALOG
        self.tools.statuses["ws-fd420d-de-1"] = "gone"
        run = self.engine.retry(run)
        self.assertEqual(run.stands, "stop")
        self.assertIn("auto-mode settings dialog", run.reason)

    def test_a_dialog_esc_could_not_close_stops_naming_it(self):
        run = self.asked()
        self.tools.prompt_fails, self.tools.screens[run.pane] = "agent still shows the auto-mode settings dialog after esc", self.DIALOG
        run = self.engine.answer(run, "v2")
        self.assertEqual(run.stands, "stop")
        self.assertIn("auto-mode settings dialog", run.reason)

    def test_the_offer_esc_could_not_close_stops_naming_it(self):
        run = self.asked()
        self.tools.prompt_fails, self.tools.screens[run.pane] = "agent still shows the offer to teach auto mode after esc", PANE_OFFER
        run = self.engine.answer(run, "v2")
        self.assertIn("offer to teach auto mode", run.reason)
        self.assertIn("esc", run.reason)

    def test_the_live_offer_with_long_borders_is_named_when_the_tail_is_cut(self):
        run = self.asked()
        live = PANE_OFFER.replace("\n\n❯\n", "\n" + "─" * 120 + "\n❯\n" + "─" * 120 + "\n")
        self.tools.prompt_fails, self.tools.screens[run.pane] = "agent still shows the offer to teach auto mode after esc", live
        run = self.engine.answer(run, "v2")
        self.assertIn("offer to teach auto mode", run.reason)

    def test_another_failed_prompt_keeps_the_error_and_points_at_the_pane(self):
        run = self.asked()
        self.tools.prompt_fails, self.tools.screens[run.pane] = self.BLOCKED, "Allow edit? | 1. Yes 2. No"
        run = self.engine.answer(run, "v2")
        self.assertIn("agent_blocked", run.reason)
        self.assertIn("Look in the agent's pane", run.reason)
        self.assertNotIn("Allow edit?", "".join([run.reason, *self.source.sent, *self.tools.bodies, (self.engine.store.root / "events.jsonl").read_text()]))
        self.assertNotIn("auto-mode", run.reason)


class Facts(Case):
    def gate(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", load("gated"), self.source)
        return self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")

    def test_a_run_at_a_gate_has_its_report_and_the_commands_that_answer_it(self):
        run = self.gate()
        facts = self.engine.facts(run)
        self.assertEqual(set(facts), FACTS)
        self.assertEqual(set(facts["files"]), {"folder", "work_item", "reports"})
        self.assertEqual(facts["files"]["work_item"], str(self.kept() / "work-item.md"))
        self.assertEqual(facts["report"], str(self.kept() / "tasks.md"))
        self.assertEqual(set(facts["choices"]), {"options", "typed"})
        self.assertEqual([set(o) for o in facts["choices"]["options"]], [{"label", "command", "words"}])
        self.assertEqual(facts["choices"]["options"][0]["command"], "approve")
        self.assertEqual((facts["choices"]["typed"]["command"], facts["choices"]["typed"]["step"]), ("send-to", "tasks"))
        self.assertEqual((facts["why"], facts["next"]), (run.reason, self.engine.next_action(run)))
        self.assertEqual(set(facts["cost"]), {"rounds", "total"})

    def test_your_turn_sends_you_to_herdr_not_to_the_board(self):
        run = self.start()
        run.your_turn = True
        self.assertEqual(self.engine.next_action(run), "It's waiting for you in herdr workspace DE-1")

    def test_a_running_run_has_nothing_to_answer(self):
        facts = self.engine.facts(self.start())
        self.assertEqual(set(facts), FACTS)
        self.assertEqual((facts["why"], facts["next"], facts["report"]), ("", "", ""))
        self.assertEqual(facts["choices"], {"options": [], "typed": {}})
        self.assertEqual(facts["state"], "working")

    def test_events_are_the_last_eight_without_spend(self):
        run = self.gate()
        for n in range(10):
            self.engine.store.event(run, "resumed", step=str(n))
        events = self.engine.facts(run)["events"]
        self.assertEqual(len(events), 8)
        self.assertEqual(set(events[0]), {"at", "type", "step"})
        self.assertEqual(events[-1]["step"], "9")

    def test_a_round_with_no_price_has_a_null_cost(self):
        run = self.start()
        self.engine.store.event(run, "spent", step="tasks", turns=2, model="", tokens_in=10, tokens_out=5, minutes=1.0, usd=None)
        cost = self.engine.facts(run)["cost"]
        self.assertEqual(set(cost["rounds"][0]), {"step", "turns", "tokens_in", "tokens_out", "minutes", "usd"})
        self.assertIsNone(cost["rounds"][0]["usd"])
        self.assertIsNone(cost["total"]["usd"])
        self.assertIn("unpriced", self.engine.explain(run))

    def test_the_text_comes_from_the_same_facts(self):
        text = self.engine.explain(self.gate())
        self.assertIn(f"Read: {self.kept() / 'tasks.md'}", text)
        self.assertEqual(text.splitlines()[1].startswith("Why: "), True)


if __name__ == "__main__":
    unittest.main()
