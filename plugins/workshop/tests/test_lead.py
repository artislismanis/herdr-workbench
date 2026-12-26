import isolation  # noqa: F401
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case  # noqa: E402

from workshop import boardview, lead, stopcards  # noqa: E402
from workshop.__main__ import keep  # noqa: E402
from workshop.engine import RETRY_AFTER  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.tools import UsageLimit  # noqa: E402

DECIDED = "- Databricks profile: `dev`, for every command and check."


class Lead(Case):
    def setUp(self):
        super().setUp()
        self.repos = self.root / "repos"
        (self.repos / "repo").mkdir(parents=True)
        self.workflow = self.repos / "repo" / "workflow.md"
        self.workflow.write_text(f"- Stacks: git-spice.\n\n## Standing decisions\n\n{DECIDED}\n", encoding="utf-8")
        patch = mock.patch.dict(os.environ, {"WORKSHOP_REPOS": str(self.repos), "WORKSHOP_PROMPTS": str(self.root / "none")})
        patch.start()
        self.addCleanup(patch.stop)
        self.calls, self.tagged = [], []
        self.reply = {"answer": "Use `dev`.", "rule": DECIDED, "suggest": ""}

    def claude(self, prompt, model, tools, **how):
        self.calls.append(prompt)
        self.tagged.append(how.get("tags"))
        return {"result": json.dumps(self.reply), "model": model, "usd": 0.5, "turns": 1, "tokens_in": 10, "tokens_out": 5, "minutes": 0.1}

    def asking(self):
        self.tools.claude = self.claude
        run = self.start()
        (self.kept() / "ask.md").write_text("Ask: Which Databricks profile?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        self.tools.statuses["ws-fd420d-de-1"] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(run.stands, "wait")
        return run

    def test_the_shared_decisions_are_read_beside_the_repos_own(self):
        shared = self.root / "workflow.md"
        shared.write_text("## Standing decisions\n\n- Shared: ask first.\n", encoding="utf-8")
        lead.look(self.engine, self.asking(), {})
        self.assertIn("- Shared: ask first.", self.calls[0])
        self.assertIn(DECIDED, self.calls[0])

    def test_a_question_the_decisions_settle_is_answered(self):
        run = lead.look(self.engine, self.asking(), {})
        self.assertEqual(run.stands, "working")
        self.assertIn("Use `dev`.", (self.kept() / "answers.md").read_text(encoding="utf-8"))
        self.assertIn("From: " + DECIDED, self.source.reports[-1])
        self.assertIn(DECIDED, self.calls[0])
        self.assertEqual(self.tagged, [{"repo": run.repo, "ticket": run.key, "role": "operator", "step": "operator"}])
        self.assertNotIn("intervened", [e["type"] for e in self.engine.store.history()])
        self.assertFalse([r for r in self.source.reports if "No longer needed" in r])

    def test_a_rule_in_agents_md_settles_a_question(self):
        rule = "- Use the `dev` profile."
        run = self.asking()
        repo = Path(run.repo_path)
        (repo / "AGENTS.md").write_text(rule, encoding="utf-8")
        (repo / "CLAUDE.md").write_text("@AGENTS.md", encoding="utf-8")
        self.reply["rule"] = rule
        self.assertEqual(lead.look(self.engine, run, {}).stands, "working")
        self.assertIn(rule, self.calls[0])

    def test_guidance_that_links_to_itself_is_read_once(self):
        (self.root / "AGENTS.md").write_text("- Use tabs.", encoding="utf-8")
        (self.root / "CLAUDE.md").symlink_to("AGENTS.md")
        self.assertEqual(lead.repo_guidance(self.root), "- Use tabs.")

    def test_a_long_agents_md_leaves_room_for_claude_md(self):
        (self.root / "AGENTS.md").write_text("a" * (lead.GUIDANCE + 1), encoding="utf-8")
        (self.root / "CLAUDE.md").write_text("- Use tabs.", encoding="utf-8")
        said = lead.repo_guidance(self.root)
        self.assertIn("- Use tabs.", said)
        self.assertIn("AGENTS.md is cut here", said)
        self.assertNotIn("CLAUDE.md is cut here", said)

    def test_files_that_link_to_each_other_read_as_empty(self):
        (self.root / "AGENTS.md").symlink_to("CLAUDE.md")
        (self.root / "CLAUDE.md").symlink_to("AGENTS.md")
        self.assertEqual(lead.repo_guidance(self.root), "")

    def test_an_import_line_is_no_rule(self):
        (self.root / "CLAUDE.md").write_text("@AGENTS.md\n- Mail ops@example.com first.\n  @docs/rules.md\n@~/mine\n", encoding="utf-8")
        self.assertEqual(lead.repo_guidance(self.root), "- Mail ops@example.com first.")

    def test_a_decorator_in_an_example_is_kept(self):
        (self.root / "AGENTS.md").write_text("Cache it:\n\n    @cached\n    @app.route\n    def f(): ...", encoding="utf-8")
        said = lead.repo_guidance(self.root)
        self.assertIn("@cached", said)
        self.assertIn("@app.route", said)

    def test_a_spent_budget_is_never_offered_to_it(self):
        run = self.asking()
        run.over_budget = True
        lead.look(self.engine, run, {})
        self.assertEqual((self.calls, run.stands), ([], "wait"))

    def test_an_answer_it_cant_trace_to_a_decision_is_only_a_suggestion(self):
        self.reply = {"answer": "Use `prod`.", "rule": "- Always prod.", "suggest": ""}
        run = lead.look(self.engine, self.asking(), {})
        self.assertEqual(run.stands, "wait")
        self.assertEqual(lead.suggestion(self.engine, run), "Use `prod`.")

    def test_each_question_gets_one_look(self):
        self.reply = {"answer": "", "rule": "", "suggest": "Ask Jason."}
        run = self.asking()
        lead.look(self.engine, run, {})
        lead.look(self.engine, run, {})
        self.assertEqual(len(self.calls), 1)

    def test_a_gate_is_never_its_to_answer(self):
        run = self.asking()
        run.current["kind"] = "gate"
        lead.look(self.engine, run, {})
        self.assertEqual(self.calls, [])

    def test_it_stops_at_the_daily_cap(self):
        self.reply = {"answer": "", "rule": "", "suggest": ""}
        run = self.asking()
        self.engine.store.event(run, "spent", step="operator", usd=5.0, turns=1, model="m", tokens_in=1, tokens_out=1, minutes=0.1)
        lead.look(self.engine, run, {})
        self.assertEqual(self.calls, [])

    def test_your_answer_to_a_question_it_left_joins_the_decisions(self):
        self.reply = {"answer": "", "rule": "", "suggest": ""}
        run = lead.look(self.engine, self.asking(), {})
        self.assertTrue(lead.left(self.engine, run))
        self.assertEqual(lead.unsettled(self.engine, run), run.reason)
        lead.remember(run, lead.unsettled(self.engine, run), "Use `dev`.")
        self.assertTrue(self.workflow.read_text(encoding="utf-8").endswith(f"{DECIDED}\n- Which Databricks profile? Use `dev`.\n"))


    def left_with_a_card(self):
        self.reply = {"answer": "", "rule": "", "suggest": "", "card": "Ask: Which profile runs the checks?\nWhy now: Two exist.\nOption 1: Yes.\nRecommendation: 1, it is safe.\n"}
        run = lead.look(self.engine, self.asking(), {})
        self.assertEqual(lead.seen_of(self.engine.store.files(run))["card"], self.reply["card"].strip())
        return run

    def test_its_card_is_asked_to_meet_the_standard(self):
        for part in ("one issue", "three where three real choices exist", "its gain and its cost", "what was checked"):
            self.assertIn(part, lead.ASK)

    def test_your_answer_after_a_lead_card_is_kept_under_the_agent_ask(self):
        run = self.left_with_a_card()
        self.assertTrue(lead.left(self.engine, run))
        lead.remember(run, lead.unsettled(self.engine, run), "Use `dev`.")
        self.assertTrue(self.workflow.read_text(encoding="utf-8").endswith("\n- Which Databricks profile? Use `dev`.\n"))

    def test_a_lead_card_starts_no_second_look(self):
        lead.look(self.engine, self.left_with_a_card(), {})
        self.assertEqual(len(self.calls), 1)

    def test_keep_refuses_an_answer_that_holds_a_secret(self):
        self.reply = {"answer": "", "rule": "", "suggest": ""}
        run = lead.look(self.engine, self.asking(), {})
        before, token = self.workflow.read_text(encoding="utf-8"), "ghp_" + "a1B2c3D4e5F6" * 3
        with self.assertRaisesRegex(ToolError, "looks like a GitHub token"):
            keep(self.engine, run, f"Use {token}.")
        self.assertEqual(self.workflow.read_text(encoding="utf-8"), before)
        self.assertNotIn("decision_kept", [e["type"] for e in self.engine.store.history()])


class LeadFile(unittest.TestCase):
    def test_a_half_written_file_reads_as_nothing_seen(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / lead.LEAD).write_text('{"question": "x', encoding="utf-8")
            self.assertEqual(lead.seen_of(Path(folder)), {})


class LeadOnTheLimit(Lead):
    """A look a usage limit refuses is made after the reset, not given up."""

    RESET = 9000.0

    def refusing(self, error):
        self.limited = [error]

        def claude(prompt, model, tools, **how):
            if self.limited:
                raise self.limited[0]
            return self.claude(prompt, model, tools, **how)

        self.tools.claude = claude

    def after(self, run):
        return json.loads((self.engine.store.files(run) / lead.LEAD).read_text(encoding="utf-8")).get("after")

    def left_for_you(self):
        return "lead_left" in [e["type"] for e in self.engine.store.history()]

    def test_a_stop_it_could_not_look_at_waits_for_the_reset(self):
        self.refusing(UsageLimit("limit", self.RESET))
        run = self.park_gone(self.start())
        step = run.current["id"]
        run = lead.look_stopped(self.engine, run, {})
        self.assertEqual((run.stands, self.left_for_you(), self.after(run)), ("stop", False, self.RESET + RETRY_AFTER))
        self.assertEqual(lead.suggestion(self.engine, run), "")
        self.now = self.RESET
        lead.look_stopped(self.engine, run, {})
        self.limited.clear()
        self.assertEqual(self.calls, [])  # no look before the reset, so none made
        self.now = self.RESET + RETRY_AFTER
        self.reply = {"retry": True, "note": "", "why": "Gone."}
        run = lead.look_stopped(self.engine, run, {})
        self.assertEqual((len(self.calls), run.stands), (1, "working"))
        self.assertEqual(self.tagged, [{"repo": run.repo, "ticket": run.key, "role": "operator", "step": step}])

    def test_with_resume_in_act_it_skips_a_stop_that_resume_takes(self):
        for acts, calls in (({"resume"}, 0), (set(), 1)):
            with self.subTest(acts=acts):
                self.setUp()
                self.tools.claude, self.reply = self.claude, {"retry": False, "note": "", "why": "Gone."}
                self.engine.acts = frozenset(acts)
                self.tools.resets = self.RESET  # the transcript says the limit cut it off
                run = self.park_gone(self.start())
                for self.now in (1000.0, self.RESET + RETRY_AFTER):
                    lead.look_stopped(self.engine, run, {})
                self.assertEqual(len(self.calls), calls)

    def test_a_question_it_could_not_look_at_waits_for_the_reset(self):
        self.tools.claude = self.claude
        run = self.asking()
        self.refusing(UsageLimit("limit", self.RESET))
        run = lead.look(self.engine, run, {})
        self.assertEqual((run.stands, self.left_for_you(), self.after(run)), ("wait", False, self.RESET + RETRY_AFTER))
        self.now = self.RESET
        lead.look(self.engine, run, {})
        self.limited.clear()
        self.assertEqual(self.calls, [])
        self.now = self.RESET + RETRY_AFTER
        run = lead.look(self.engine, run, {})
        self.assertEqual((len(self.calls), run.stands), (1, "working"))

    def test_another_failure_is_left_for_you_as_before(self):
        self.refusing(ToolError("claude failed: nope"))
        run = lead.look_stopped(self.engine, self.park_gone(self.start()), {})
        self.assertEqual((self.left_for_you(), self.after(run)), (True, None))


class LeadOnStops(Lead):
    def held(self):
        self.tools.claude = self.claude
        return self.park_gone(self.start())

    def test_a_passing_stop_runs_the_step_once_more(self):
        self.reply = {"retry": True, "note": "Start the tasks again.", "why": "The agent went away mid-step."}
        run = lead.look_stopped(self.engine, self.held(), {})
        self.assertEqual(run.stands, "working")
        self.assertIn("The Operator: The agent went away mid-step. Start the tasks again.", self.source.reports[-1])
        self.assertIn("has gone", self.calls[0])
        self.assertEqual([e["type"] for e in self.engine.store.history() if e["type"].startswith("lead_")], ["lead_retried"])
        self.assertNotIn("intervened", [e["type"] for e in self.engine.store.history()])

    def test_it_retries_a_step_once_for_a_reason(self):
        self.reply = {"retry": True, "note": "", "why": "Gone."}
        run = lead.look_stopped(self.engine, self.held(), {})
        self.tools.statuses["ws-fd420d-de-1"] = "gone"
        run = self.engine.advance(run)
        self.assertEqual(run.stands, "stop")
        run.reason = "Agent ws-c2652c-850-build-12 has gone, so tasks has no report."  # the same kind of reason, in other words
        lead.look_stopped(self.engine, run, {})
        self.assertEqual(len(self.calls), 1)
        card = stopcards.cards(self.engine, run)[0]
        self.assertIn("Why now: The Operator retried tasks once, and it stopped again for the same reason.", card.context)

    def test_another_reason_on_the_step_gets_its_own_retry(self):
        self.reply = {"retry": True, "note": "", "why": "Gone."}
        run = lead.look_stopped(self.engine, self.held(), {})
        for reason in ("tasks ran past its time limit.", "tasks ran past its time limit again."):
            self.engine._park(run, reason, "broken")
            run = lead.look_stopped(self.engine, run, {})
        self.assertEqual((len(self.calls), run.stands), (2, "stop"))

    def card_of_a_repeat_stop(self, first, second, report=""):
        self.reply = {"retry": True, "note": "", "why": "Gone."}
        run = self.held()
        self.engine._park(run, first, "broken")
        run = lead.look_stopped(self.engine, run, {})
        self.engine._park(run, second, "broken")
        (self.engine.store.files(run) / "tasks.md").write_text(report, encoding="utf-8")
        return [" ".join(card.context) for card in stopcards.cards(self.engine, run)]

    def test_each_card_from_a_report_says_it_was_retried_once(self):
        one = "## Decision\nAsk: Which API?\nWhy now: It matters.\nOption 1: Old. Cheap.\nRecommendation: 1, it is checked.\n"
        two = "Ask: Which port?\nWhy now: It matters.\nOption 1: 80. Open.\nRecommendation: 1, it is checked.\n"
        cards = self.card_of_a_repeat_stop("tasks ran past its time limit.", "tasks ran past its time limit.", one + two)
        self.assertEqual([(card.count(lead.AGAIN.format(step="tasks")), card.count("The Operator")) for card in cards], [(1, 1), (1, 1)])

    def test_the_board_doesnt_call_a_retry_a_suggestion(self):
        run = self.held()
        shown = lambda said: str(boardview.needs_you(run, "", 200, said))
        self.assertNotIn("suggests", shown(lead.AGAIN.format(step="tasks")))
        self.assertIn("suggests", shown("Use v2."))

    def test_an_unsorted_reason_claims_no_same_reason(self):
        card = self.card_of_a_repeat_stop("tasks broke in a way nobody sorted.", "Something else went wrong.")[0]
        self.assertEqual(card.count(lead.AGAIN_UNSORTED.format(step="tasks")), 1)
        self.assertNotIn("same reason", card)

    def test_an_old_record_claims_no_same_reason(self):
        run = self.held()
        (self.engine.store.files(run) / lead.LEAD).write_text(json.dumps({"retried": ["tasks:*"]}), encoding="utf-8")
        self.assertEqual(lead.suggestion(self.engine, run), lead.AGAIN_UNSORTED.format(step="tasks"))

    def test_a_second_look_at_one_stop_is_dropped_after_the_first_retried(self):
        self.reply = {"retry": True, "note": "", "why": "Gone."}
        run = self.held()
        reason = run.reason
        first, second = (lead.consult_stopped(self.engine, run, {}) for _ in range(2))
        self.assertTrue(lead.still(self.engine, run, first["seen"]))
        run = lead.settle_stopped(self.engine, run, first)
        self.engine._park(run, reason, "broken")
        self.assertFalse(lead.still(self.engine, run, second["seen"]))

    def test_a_record_with_a_bare_step_gives_no_extra_retry(self):
        run = self.held()
        kept = self.engine.store.files(run) / lead.LEAD
        for question in (run.reason, "", "tasks broke in a way nobody sorted.", "build ran past its time limit."):
            kept.write_text(json.dumps({"question": question, "retried": ["tasks"]}), encoding="utf-8")
            lead.look_stopped(self.engine, run, {})
            lead.write(self.engine.store.files(run), {"question": "tasks ran past its time limit."})
            lead.look_stopped(self.engine, run, {})
        self.assertEqual(self.calls, [])

    def test_the_same_words_at_a_new_stop_hide_the_old_reading(self):
        self.reply = {"retry": False, "note": "", "why": "The same test fails each time."}
        run = lead.look_stopped(self.engine, self.held(), {})
        self.engine._park(run, run.reason, "broken")
        self.assertEqual(lead.suggestion(self.engine, run), "")
        lead.look_stopped(self.engine, run, {})
        self.assertEqual(len(self.calls), 1)

    def test_a_stop_it_leaves_shows_why_on_the_board(self):
        self.reply = {"retry": False, "note": "", "why": "The same test fails each time."}
        run = lead.look_stopped(self.engine, self.held(), {})
        self.assertEqual(run.stands, "stop")
        self.assertEqual(lead.suggestion(self.engine, run), "The same test fails each time.")
        lead.look_stopped(self.engine, run, {})
        self.assertEqual(len(self.calls), 1)

    def test_a_stop_only_you_can_clear_gets_no_look(self):
        run = self.held()
        run.reason = "Rejected at tasks: not this way"
        lead.look_stopped(self.engine, run, {})
        self.assertEqual(self.calls, [])

    def test_a_read_only_step_that_committed_gets_no_look(self):
        self.tools.claude = self.claude
        run = self.to_verify()
        self.tools.heads[0] = "c0mm1t"
        run = self.finish_agent(run, run.step_agent, "ai-review", "VERDICT: PASS\n")
        self.assertEqual((run.stands, run.reason), ("stop", "ai-review is read-only but changed files."))
        lead.look_stopped(self.engine, run, {})
        self.assertEqual(self.calls, [])

    def test_the_reviews_call_gets_no_look(self):
        run = self.held()
        run.reason = "The AI review needs your call. See /ai-review.md."
        lead.look_stopped(self.engine, run, {})
        self.assertEqual(self.calls, [])

    def test_an_expired_login_gets_no_look(self):
        run = self.held()
        for what in ("failed", "didn't finish in 2 minutes"):
            run.reason = f"login: preflight {what}, so qa didn't run. See qa.md."
            lead.look_stopped(self.engine, run, {})
        self.assertEqual(self.calls, [])

    def test_a_loop_out_of_rounds_gets_no_look(self):
        run = self.held()
        for reason in ("ai-review still says CHANGES_NEEDED after 3 rounds. See it.", "CI still fails. See ci.md.", "The branch couldn't move onto the PR below it.", "fix-ci's fixes failed twice on one premise, and its diagnostic didn't support a different one. See fix-ci.md."):
            run.reason = reason
            lead.look_stopped(self.engine, run, {})
        self.assertEqual(self.calls, [])

    def test_a_talk_with_you_gets_no_look(self):
        run = self.held()
        run.current["interactive"] = True
        lead.look_stopped(self.engine, run, {})
        self.assertEqual(self.calls, [])

    def test_stops_have_a_daily_cap_of_their_own(self):
        run = self.held()
        self.engine.store.event(run, "spent", step="operator", stops=True, usd=5.0, turns=1, model="m", tokens_in=1, tokens_out=1, minutes=0.1)
        lead.look_stopped(self.engine, run, {})
        self.assertEqual(self.calls, [])
        lead.look_stopped(self.engine, run, {"stops_usd": 6})
        self.assertEqual(len(self.calls), 1)

    def test_a_reply_it_cant_read_leaves_the_stop_with_you(self):
        self.reply = ["not", "an", "object"]
        run = lead.look_stopped(self.engine, self.held(), {})
        self.assertEqual(run.stands, "stop")


if __name__ == "__main__":
    unittest.main()
