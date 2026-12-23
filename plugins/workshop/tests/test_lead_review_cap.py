import isolation  # noqa: F401
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_lead  # noqa: E402
from fakes import Case, stacked_on_a_conflict, to_draft  # noqa: E402

from workshop import lead, stopcards, tick  # noqa: E402
from workshop.boardview import heading  # noqa: E402
from workshop.engine import RETRY_AFTER  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.tools import UsageLimit  # noqa: E402

BLOCKING = "## Findings\n\n### F1 blocking: The total is wrong\nIn `a.py:3`, add the tax.\n\n### F2 note: A name is vague\n\n### F3 blocking: The file stays open\nIn `b.py:9`, close it.\n"
FIXABLE = {"retry": True, "why": "Both name a fix."}


class Capped(Case):
    """A real run stopped at the round cap of the shipped `ai-review`."""

    writes_notes = True
    claude = test_lead.Lead.claude

    def setUp(self):
        super().setUp()
        patch = mock.patch.dict(os.environ, {"WORKSHOP_REPOS": str(self.root / "none"), "WORKSHOP_PROMPTS": str(self.root / "none")})
        patch.start()
        self.addCleanup(patch.stop)
        self.calls, self.tagged, self.reply = [], [], FIXABLE
        self.tools.claude = self.claude
        self.engine.acts = frozenset({"fix"})

    def turn(self, run, report):
        (self.kept() / f"{run.current['id']}.md").write_text(report, encoding="utf-8")
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        return self.engine.advance(run)

    def to_cap(self, run, body=BLOCKING):
        for _ in range(9):
            if run.status != "running":
                break
            run.premises = {}  # or the run stops for two fixes on one premise, before the cap
            report = f"{body}\nVERDICT: CHANGES_NEEDED\n" if run.current["id"] == "ai-review" else "Done\n"
            run = self.turn(run, report)
        self.assertEqual(run.status, "parked")
        self.assertIn(lead.CAP, run.reason)
        return run

    def at_cap(self, body=BLOCKING):
        review = next(s for s in load("ticket")["steps"] if s["id"] == "ai-review")
        implement = next(s for s in to_draft()["steps"] if s["id"] == "implement")
        run = self.engine.start("repo", "DE-1", self.root, "main", {"name": "x", "steps": [implement, review]}, self.source)
        return self.to_cap(run, body)

    def looks(self):
        return [prompt for prompt in self.calls if prompt.startswith(lead.REVIEWED[:60])]

    def look(self, run):
        return lead.look_stopped(self.engine, run, {})

    def events(self, *types):
        return [e for e in self.engine.store.history() if e["type"] in types]

    def test_one_tick_sends_it_back_with_every_blocking_finding(self):
        run = self.at_cap()
        tick.ask_lead(self.engine, {})
        run = self.engine.store.load(run.repo, run.key)
        self.assertEqual(run.status, "running")
        note = self.events("retried")[-1]["note"]
        self.assertIn("- F1: The total is wrong\n- F3: The file stays open", note)
        self.assertNotIn("F2", note)
        self.assertNotIn(FIXABLE["why"], note)
        self.assertIn("add the tax", self.looks()[0])
        self.assertEqual([e["type"] for e in self.events("lead_retried", "lead_acted", "intervened")], ["lead_retried", "lead_acted"])
        self.assertEqual(self.events("lead_acted")[0]["act"], "fix")

    def unlooked(self, run):
        """A tick's looks leave the stop as it was: no model call, nothing written."""
        tick.ask_lead(self.engine, {})
        run = self.engine.store.load(run.repo, run.key)
        self.assertEqual((run.status, self.looks(), self.events("lead_retried", "lead_left")), ("parked", [], []))
        self.assertFalse((self.engine.store.files(run) / lead.LEAD).exists())

    def test_a_high_risk_run_is_yours(self):
        def by_cell(run):
            run.cell = "M-high"
            self.engine.save(run)

        ways = {
            "cell": by_cell,
            "rating": lambda run: self.engine.store.note(run.repo, f"prep-{run.key}", "rated", risk="high", suggested="high", by="you"),
            "label": lambda run: setattr(self.engine, "risk_for", lambda run: "high"),
            "unreadable ticket": lambda run: setattr(self.engine, "risk_for", mock.Mock(side_effect=ToolError("Jira is down"))),
        }
        for way, mark in ways.items():
            with self.subTest(way=way):
                self.setUp()
                run = self.at_cap()
                mark(run)
                self.unlooked(run)
                run = self.engine.store.load(run.repo, run.key)
                self.assertEqual(heading(run), "Needs you")
                self.assertTrue(stopcards.cards(self.engine, run)[0].options)

    def test_a_conflict_below_leaves_a_high_risk_run_stopped(self):
        for way, risk in {"high": mock.Mock(return_value="high"), "unreadable ticket": mock.Mock(side_effect=ToolError("Jira is down")), "low": mock.Mock(return_value="low")}.items():
            for acts in ({"fix"}, set()):
                with self.subTest(way=way, acts=acts):
                    self.setUp()
                    run = self.at_cap()
                    self.engine.acts, self.engine.risk_for = frozenset(acts), risk
                    stacked_on_a_conflict(self, run)
                    tick.restack_all(self.engine)
                    status = "running" if way == "low" else "parked"
                    self.assertEqual(self.engine.store.load(run.repo, run.key).status, status)

    def test_a_run_an_open_question_names_is_left(self):
        run = self.at_cap()
        card = {"ask": "Go on?", "why_now": [], "options": [], "picked": None, "why": "", "holds_up": f"{run.repo}/{run.key} waits."}
        self.engine.store.write("asks.json", {"rows": {"lead|1|x": {"number": 1, "since": "2026-01-01T00:00:00Z", "card": card}}})
        self.unlooked(run)
        self.engine.store.write("asks.json", {"rows": {}})
        tick.ask_lead(self.engine, {})
        self.assertEqual(self.engine.store.load(run.repo, run.key).status, "running")

    def test_the_ticket_gets_the_ids_and_no_summary(self):
        run = self.at_cap(BLOCKING.replace("The file stays open", "Key made-up-token is logged"))
        before = len(self.source.sent)
        tick.ask_lead(self.engine, {})
        posted = "\n".join(self.source.sent[before:])
        self.assertIn("Retrying ai-review. The lead agent sent it back to fix F1, F3.", posted)
        for summary in ("The total is wrong", "made-up-token"):
            self.assertNotIn(summary, posted)
            self.assertIn(summary, self.events("retried")[-1]["note"])
            self.assertIn(summary, (self.engine.store.files(run) / "answers.md").read_text(encoding="utf-8"))

    def test_the_second_stop_is_retried_and_the_third_is_yours(self):
        run = self.look(self.at_cap())
        run = self.look(self.to_cap(run))
        self.assertEqual(run.status, "running")
        run = self.to_cap(run)
        self.engine = self.fresh_engine()
        self.engine.acts = frozenset({"fix"})
        run = self.look(self.engine.store.load(run.repo, run.key))
        self.assertEqual((run.status, len(self.looks()), len(self.events("lead_retried"))), ("parked", 2, 2))
        self.assertIn("2 times", lead.suggestion(self.engine, run))
        self.assertEqual(lead.seen_of(self.engine.store.files(run))["retried"], [])
        self.look(run)
        self.assertEqual(len(self.events("lead_left")), 1)

    def test_it_neither_uses_up_the_retry_of_a_step_nor_is_used_up_by_it(self):
        run = self.at_cap()
        lead.write(self.engine.store.files(run), {"also_retried": ["ai-review:other"]})
        run = self.look(run)
        self.assertEqual(run.status, "running")
        self.assertEqual(lead.seen_of(self.engine.store.files(run))["retried"], ["ai-review:other"])

    def test_a_scope_call_is_left_with_its_reason(self):
        self.reply = {"retry": False, "why": "F1 asks whether tax is in scope."}
        run = self.look(self.at_cap())
        self.assertEqual(run.status, "parked")
        self.assertEqual(lead.suggestion(self.engine, run), "F1 asks whether tax is in scope.")
        self.look(run)
        self.assertEqual(len(self.looks()), 1)

    def test_a_report_it_cant_act_on_is_left_without_a_call(self):
        for body in ("The total is wrong.", "## Findings\n\n### F1 note: A name is vague\n", BLOCKING + "\n### F4 needs you: Which tax?\n"):
            with self.subTest(body=body):
                self.setUp()
                run = self.look(self.at_cap(body))
                self.assertEqual((run.status, self.looks()), ("parked", []))
                self.assertTrue(lead.suggestion(self.engine, run))

    def test_without_fix_in_act_it_gets_no_look(self):
        run = self.at_cap()
        self.engine.acts = frozenset({"merge", "resume"})
        self.assertEqual((self.look(run).status, self.looks()), ("parked", []))

    def test_another_steps_cap_stays_yours(self):
        run = self.at_cap()
        for step, reason in (("security", "security still says CHANGES_NEEDED after 2 rounds."), ("qa", "qa still says FAIL after 2 rounds."), ("proof", "proof still says FAIL after 2 rounds.")):
            run.current["id"], run.reason = step, reason
            self.look(run)
        self.assertEqual(self.looks(), [])

    def test_it_pays_from_the_budget_for_stops(self):
        run = self.at_cap()
        lead.look_stopped(self.engine, run, {"daily_usd": 0})
        self.assertEqual((len(self.looks()), [e["step"] for e in self.events("spent") if e["step"].startswith("lead")]), (1, [lead.STOPS_SPEND]))

    def test_off_or_out_of_budget_it_gets_no_look(self):
        run = self.at_cap()
        for settings in ({"enabled": False}, {"stops_usd": 0}):
            lead.look_stopped(self.engine, run, settings)
        self.assertEqual(self.looks(), [])

    def test_a_look_the_limit_refuses_waits_for_the_reset(self):
        run = self.at_cap()
        self.tools.claude = mock.Mock(side_effect=UsageLimit("limit", 9000.0))
        run = self.look(run)
        self.assertEqual((run.status, self.events("lead_left"), lead.seen_of(self.engine.store.files(run)).get("capped")), ("parked", [], None))
        self.tools.claude = self.claude
        self.now = 9000.0
        self.look(run)
        self.assertEqual(self.looks(), [])
        self.now = 9000.0 + RETRY_AFTER
        self.assertEqual(self.look(run).status, "running")

    def test_your_answer_meanwhile_wins_even_where_it_stops_again(self):
        run = self.at_cap()
        found = lead.consult_stopped(self.engine, run, {})
        run = self.to_cap(self.engine.retry(run))
        tick.ask_lead(self.engine, {}, [(run.repo, run.key, "stop", found)])
        self.assertEqual(self.events("lead_retried", "lead_left"), [])
        self.assertEqual(self.engine.store.load(run.repo, run.key).status, "parked")


if __name__ == "__main__":
    unittest.main()
