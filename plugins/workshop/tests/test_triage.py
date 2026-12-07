import json
import os
import sys
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case  # noqa: E402

from workshop import triage  # noqa: E402
from workshop.engine import RETRY_AFTER  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.tick import consult_triage  # noqa: E402
from workshop.tools import UsageLimit  # noqa: E402

DECIDED = "- Databricks profile: `dev`, for every command and check."


class Triage(Case):
    def setUp(self):
        super().setUp()
        self.repos = self.root / "repos"
        (self.repos / "repo").mkdir(parents=True)
        self.workflow = self.repos / "repo" / "workflow.md"
        self.workflow.write_text(f"- Stacks: git-spice.\n\n## Standing decisions\n\n{DECIDED}\n", encoding="utf-8")
        patch = mock.patch.dict(os.environ, {"WORKSHOP_REPOS": str(self.repos), "WORKSHOP_PROMPTS": str(self.root / "none")})
        patch.start()
        self.addCleanup(patch.stop)
        self.calls = []
        self.reply = {"answer": "Use `dev`.", "rule": DECIDED, "suggest": ""}

    def claude(self, prompt, model, tools):
        self.calls.append(prompt)
        return {"result": json.dumps(self.reply), "model": model, "usd": 0.5, "turns": 1, "tokens_in": 10, "tokens_out": 5, "minutes": 0.1}

    def asking(self):
        self.tools.claude = self.claude
        run = self.start()
        (self.kept() / "ask.md").write_text("Ask: Which Databricks profile?", encoding="utf-8")
        self.tools.statuses["ws-de-1"] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(run.status, "waiting")
        return run

    def test_a_question_the_decisions_settle_is_answered(self):
        run = triage.look(self.engine, self.asking(), {})
        self.assertEqual(run.status, "running")
        self.assertIn("Use `dev`.", (self.kept() / "answers.md").read_text(encoding="utf-8"))
        self.assertIn("From: " + DECIDED, self.source.reports[-1])
        self.assertIn(DECIDED, self.calls[0])
        self.assertNotIn("intervened", [e["type"] for e in self.engine.store.history()])
        self.assertFalse([r for r in self.source.reports if "No longer needed" in r])

    def test_a_spent_budget_is_never_offered_to_it(self):
        run = self.asking()
        run.over_budget = True
        triage.look(self.engine, run, {})
        self.assertEqual((self.calls, run.status), ([], "waiting"))

    def test_an_answer_it_cant_trace_to_a_decision_is_only_a_suggestion(self):
        self.reply = {"answer": "Use `prod`.", "rule": "- Always prod.", "suggest": ""}
        run = triage.look(self.engine, self.asking(), {})
        self.assertEqual(run.status, "waiting")
        self.assertEqual(triage.suggestion(self.engine, run), "Use `prod`.")

    def test_each_question_gets_one_look(self):
        self.reply = {"answer": "", "rule": "", "suggest": "Ask Jason."}
        run = self.asking()
        triage.look(self.engine, run, {})
        triage.look(self.engine, run, {})
        self.assertEqual(len(self.calls), 1)

    def test_a_gate_is_never_its_to_answer(self):
        run = self.asking()
        run.current["kind"] = "gate"
        triage.look(self.engine, run, {})
        self.assertEqual(self.calls, [])

    def test_it_stops_at_the_daily_cap(self):
        self.reply = {"answer": "", "rule": "", "suggest": ""}
        run = self.asking()
        self.engine.store.event(run, "spent", step="triage", usd=5.0, turns=1, model="m", tokens_in=1, tokens_out=1, minutes=0.1)
        triage.look(self.engine, run, {})
        self.assertEqual(self.calls, [])

    def test_your_answer_to_a_question_it_left_joins_the_decisions(self):
        self.reply = {"answer": "", "rule": "", "suggest": ""}
        run = triage.look(self.engine, self.asking(), {})
        self.assertTrue(triage.left(self.engine, run))
        self.assertEqual(triage.unsettled(self.engine, run), run.reason)
        triage.remember(run, triage.unsettled(self.engine, run), "Use `dev`.")
        self.assertTrue(self.workflow.read_text(encoding="utf-8").endswith(f"{DECIDED}\n- Which Databricks profile? Use `dev`.\n"))

    def test_an_older_look_logged_as_the_lead_agent_still_counts(self):
        run = self.asking()
        with (self.engine.store.root / "events.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps({"at": "2026-11-23T10:00:00Z", "type": "lead_retried", "repo": run.repo, "key": run.key, "step": "lead"}) + "\n")
            log.write(json.dumps({"at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "type": "spent", "repo": run.repo, "key": run.key, "step": "lead", "usd": 5.0}) + "\n")
        found = self.engine.store.history()[-2:]
        self.assertEqual([(e["type"], e["step"]) for e in found], [("triage_retried", "lead"), ("spent", "triage")])
        triage.look(self.engine, run, {})
        self.assertEqual(self.calls, [])

    def test_an_older_run_keeps_what_it_saw_in_lead_json(self):
        run = self.asking()
        (self.engine.store.files(run) / "lead.json").write_text(json.dumps({"question": run.reason, "answer": "", "suggest": "Use `dev`."}), encoding="utf-8")
        self.assertEqual((triage.suggestion(self.engine, run), triage.left(self.engine, run)), ("Use `dev`.", True))
        triage.look(self.engine, run, {})
        self.assertEqual(self.calls, [])

    def test_lead_settings_turn_it_off_until_triage_has_its_own(self):
        self.asking()
        self.assertEqual(consult_triage(self.engine, {"lead": {"enabled": False}}), [])
        self.assertEqual(self.calls, [])
        self.assertEqual(len(consult_triage(self.engine, {"lead": {"enabled": False}, "triage": {"enabled": True}})), 1)


class TriageOnTheLimit(Triage):
    """A look the 5h limit refuses is made after the reset, not given up."""

    RESET = 9000.0

    def refusing(self, error):
        self.limited = [error]

        def claude(prompt, model, tools):
            if self.limited:
                raise self.limited[0]
            return self.claude(prompt, model, tools)

        self.tools.claude = claude

    def after(self, run):
        return json.loads((self.engine.store.files(run) / triage.SEEN).read_text(encoding="utf-8")).get("after")

    def left_for_you(self):
        return "triage_left" in [e["type"] for e in self.engine.store.history()]

    def test_a_stop_it_could_not_look_at_waits_for_the_reset(self):
        self.refusing(UsageLimit("limit", self.RESET))
        run = self.park_gone(self.start())
        run = triage.look_stopped(self.engine, run, {})
        self.assertEqual((run.status, self.left_for_you(), self.after(run)), ("parked", False, self.RESET + RETRY_AFTER))
        self.assertEqual(triage.suggestion(self.engine, run), "")
        self.now = self.RESET
        triage.look_stopped(self.engine, run, {})
        self.limited.clear()
        self.assertEqual(self.calls, [])  # no look before the reset, so none made
        self.now = self.RESET + RETRY_AFTER
        self.reply = {"retry": True, "note": "", "why": "Gone."}
        run = triage.look_stopped(self.engine, run, {})
        self.assertEqual((len(self.calls), run.status), (1, "running"))

    def test_a_question_it_could_not_look_at_waits_for_the_reset(self):
        self.tools.claude = self.claude
        run = self.asking()
        self.refusing(UsageLimit("limit", self.RESET))
        run = triage.look(self.engine, run, {})
        self.assertEqual((run.status, self.left_for_you(), self.after(run)), ("waiting", False, self.RESET + RETRY_AFTER))
        self.now = self.RESET
        triage.look(self.engine, run, {})
        self.limited.clear()
        self.assertEqual(self.calls, [])
        self.now = self.RESET + RETRY_AFTER
        run = triage.look(self.engine, run, {})
        self.assertEqual((len(self.calls), run.status), (1, "running"))

    def test_another_failure_is_left_for_you_as_before(self):
        self.refusing(ToolError("claude failed: nope"))
        run = triage.look_stopped(self.engine, self.park_gone(self.start()), {})
        self.assertEqual((self.left_for_you(), self.after(run)), (True, None))


class TriageOnStops(Triage):
    def parked(self):
        self.tools.claude = self.claude
        return self.park_gone(self.start())

    def test_a_passing_stop_runs_the_step_once_more(self):
        self.reply = {"retry": True, "note": "Start the tasks again.", "why": "The agent went away mid-step."}
        run = triage.look_stopped(self.engine, self.parked(), {})
        self.assertEqual(run.status, "running")
        self.assertIn("The triage agent: The agent went away mid-step. Start the tasks again.", self.source.reports[-1])
        self.assertIn("has gone", self.calls[0])
        self.assertEqual([e["type"] for e in self.engine.store.history() if e["type"].startswith("triage_")], ["triage_retried"])
        self.assertNotIn("intervened", [e["type"] for e in self.engine.store.history()])

    def test_it_retries_a_step_once_a_run(self):
        self.reply = {"retry": True, "note": "", "why": "Gone."}
        run = triage.look_stopped(self.engine, self.parked(), {})
        self.tools.statuses["ws-de-1"] = "gone"
        run = self.engine.advance(run)
        self.assertEqual(run.status, "parked")
        run.reason = "tasks ran past its time limit. Look at agent ws-de-1."  # a new stop, on the step it already retried
        triage.look_stopped(self.engine, run, {})
        self.assertEqual(len(self.calls), 1)

    def test_a_stop_it_leaves_shows_why_on_the_board(self):
        self.reply = {"retry": False, "note": "", "why": "The same test fails each time."}
        run = triage.look_stopped(self.engine, self.parked(), {})
        self.assertEqual(run.status, "parked")
        self.assertEqual(triage.suggestion(self.engine, run), "The same test fails each time.")
        triage.look_stopped(self.engine, run, {})
        self.assertEqual(len(self.calls), 1)

    def test_a_stop_only_you_can_clear_gets_no_look(self):
        run = self.parked()
        run.reason = "Rejected at tasks: not this way"
        triage.look_stopped(self.engine, run, {})
        self.assertEqual(self.calls, [])

    def test_the_reviews_call_gets_no_look(self):
        run = self.parked()
        run.reason = "The AI review needs your call. See /ai-review.md."
        triage.look_stopped(self.engine, run, {})
        self.assertEqual(self.calls, [])

    def test_an_expired_login_gets_no_look(self):
        run = self.parked()
        for what in ("failed", "didn't finish in 2 minutes"):
            run.reason = f"login: preflight {what}, so qa didn't run. See qa.md."
            triage.look_stopped(self.engine, run, {})
        self.assertEqual(self.calls, [])

    def test_a_loop_out_of_rounds_gets_no_look(self):
        run = self.parked()
        for reason in ("ai-review still says CHANGES_NEEDED after 3 rounds. See it.", "CI still fails. See ci.md.", "The branch couldn't move onto the PR below it."):
            run.reason = reason
            triage.look_stopped(self.engine, run, {})
        self.assertEqual(self.calls, [])

    def test_a_talk_with_you_gets_no_look(self):
        run = self.parked()
        run.current["interactive"] = True
        triage.look_stopped(self.engine, run, {})
        self.assertEqual(self.calls, [])

    def test_stops_share_the_daily_cap(self):
        run = self.parked()
        self.engine.store.event(run, "spent", step="triage", usd=5.0, turns=1, model="m", tokens_in=1, tokens_out=1, minutes=0.1)
        triage.look_stopped(self.engine, run, {})
        self.assertEqual(self.calls, [])

    def test_a_reply_it_cant_read_leaves_the_stop_with_you(self):
        self.reply = ["not", "an", "object"]
        run = triage.look_stopped(self.engine, self.parked(), {})
        self.assertEqual(run.status, "parked")


if __name__ == "__main__":
    unittest.main()
