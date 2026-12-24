"""A repeat stop says so on its card, whatever the report holds: docs/reference/lead-agent.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_lead  # noqa: E402
from fakes import Case  # noqa: E402
from workshop import lead, stopcards  # noqa: E402

CARD = "## Decision\nAsk: Which API?\nWhy now: It matters.\nOption 1: Old. Cheap.\nOption 2: New. Slow.\nRecommendation: 1, it is checked.\n"


class RepeatStopCard(Case):
    claude = test_lead.Lead.claude

    def setUp(self):
        super().setUp()
        self.calls, self.tagged, self.tools.claude = [], [], self.claude
        self.reply = {"retry": True, "note": "", "why": "Gone."}

    def test_a_report_with_its_own_card_still_says_it_was_retried(self):
        run = lead.look_stopped(self.engine, self.park_gone(self.start()), {})
        self.engine._park(run, "Agent ws-a-de-1 has gone, so tasks didn't finish.", "broken")
        (self.engine.store.files(run) / "tasks.md").write_text(CARD, encoding="utf-8")
        card = stopcards.cards(self.engine, run)[0]
        self.assertIn(lead.AGAIN.format(step="tasks"), " ".join(card.context))


if __name__ == "__main__":
    unittest.main()
