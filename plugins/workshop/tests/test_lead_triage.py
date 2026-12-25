"""The Principal brief on how its chat opens and how it brings a decision: docs/reference/lead-agent.md, Talk to the Principal."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_lead_never_builds import section  # noqa: E402
from workshop.tools import lead_brief  # noqa: E402


class LeadTriage(unittest.TestCase):
    def wanted(self, heading, *lines):
        for work_items in ("", "[ai]"):
            part = section(lead_brief(work_items), heading, "##")
            for line in lines:
                with self.subTest(work_items=work_items, line=line):
                    self.assertIn(line, part)

    def test_the_chat_opens_with_what_happened_and_the_top_three(self):
        self.wanted("Drive delivery", 'as under "Open the chat"')
        self.wanted("Open the chat", "`workshop catch-up`", "`workshop needs-you --json`", "first three of `decisions`", "your recommendation for each")

    def test_a_decision_comes_one_at_a_time_with_three_options(self):
        self.wanted("Decisions", "one decision per message", "stands on its own", "one issue", "three options, each with its trade-off", "one recommendation", "then bring the next", "While a run is live, ask in the chat", "Open no question dialog while a run is live", "`your_key`", "Settle only what they named")

    def test_a_choice_to_wait_or_drop_never_reaches_decide(self):
        self.wanted("Decisions", "Never send words that ask to wait or drop to `decide`", "`workshop hold` on a stopped run", "`workshop drop <repo>/<key>`")


if __name__ == "__main__":
    unittest.main()
