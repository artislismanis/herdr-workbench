"""Looks at stops have a budget of their own, and one retry for each reason: docs/reference/lead-agent.md."""

import isolation  # noqa: F401
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_lead  # noqa: E402
from fakes import Case  # noqa: E402
from workshop import lead  # noqa: E402
from workshop.launch import state_root  # noqa: E402
from workshop.tick import tick  # noqa: E402

CFG = {"repos": {}, "max_active": 9}
SPENT = {"usd": 5.0, "turns": 1, "model": "m", "tokens_in": 1, "tokens_out": 1, "minutes": 0.1}


class TickOnABudget(Case):
    claude = test_lead.Lead.claude

    def setUp(self):
        super().setUp()
        state_root().mkdir(parents=True, exist_ok=True)  # where a tick keeps what it skipped
        patch = mock.patch.dict(os.environ, {"WORKSHOP_REPOS": str(self.root / "none"), "WORKSHOP_PROMPTS": str(self.root / "none")})
        patch.start()
        self.addCleanup(patch.stop)
        self.calls, self.tagged, self.tools.claude = [], [], self.claude
        self.reply = {"retry": True, "note": "", "why": "The agent went away."}

    def parked(self):
        return self.park_gone(self.start())

    def load(self, run):
        return self.engine.store.load(run.repo, run.key)

    def test_a_spend_on_drafts_leaves_the_stop_its_look(self):
        run = self.parked()
        self.engine.store.event(run, "spent", step="lead", **SPENT)
        tick(self.engine, CFG)
        self.assertEqual(self.load(run).status, "running")
        self.assertEqual(lead.spent_today(self.engine, lead.STOPS_SPEND), 0.5)

    def test_a_spent_stop_budget_leaves_the_stop_but_not_a_question(self):
        run = self.parked()
        self.engine.store.event(run, "spent", step=lead.STOPS_SPEND, **SPENT)
        asking = self.engine.start("repo", "DE-2", self.root, "main", run.pipeline, self.source)
        (self.engine.store.files(asking) / "ask.md").write_text("Ask: Which API?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        self.tools.statuses[asking.agent] = "idle"
        self.assertEqual(self.engine.advance(asking).status, "waiting")
        self.reply = {"answer": "", "rule": "", "suggest": "Use v2."}
        tick(self.engine, CFG)
        self.assertEqual((len(self.calls), self.load(run).status), (1, "parked"))
        self.assertIn("Which API?", self.calls[0])


if __name__ == "__main__":
    unittest.main()
