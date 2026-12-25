import isolation  # noqa: F401
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_lead_never_builds import section  # noqa: E402
from workshop import features  # noqa: E402
from workshop.__main__ import COMMANDS  # noqa: E402
from workshop.tools import lead_brief  # noqa: E402


class LeadTab(unittest.TestCase):
    def test_the_brief_tells_the_lead_to_drive_delivery(self):
        for work_items in ("", "[ai]"):
            job = section(lead_brief(work_items), "Drive delivery", "##")
            for wanted in ("Drive delivery at pace", "most valuable change goes first", "faster or harder to break", "At each look", "top run is building", "a block in the same look", "Ask before you drop", "A pause goes to the person", "one line that unblocks", "start `workshop wait` again", "Never idle while runs build", "next planning step", "a second agent check", "stops and holds", "no progress for 15 minutes", "A report alone does not count", "Never report the same blocker twice", "bring a decision", "`p` on the Backlog tab", "`workshop merge-after`", "past `max_open_prs`", "conflict fix waiting to push, still waits for the person's go", "even when nothing is building", "Never type a yes", "spare slot", "what changed", "worst first", "Measure again"):
                with self.subTest(work_items=work_items, wanted=wanted):
                    self.assertIn(wanted, job)

    def test_the_section_names_only_real_commands(self):
        named = re.findall(r"`workshop ([a-z-]+)", section(lead_brief(""), "Drive delivery", "##"))
        self.assertTrue(named)
        self.assertEqual(set(named) - set(features.gather("COMMANDS", COMMANDS, "__main__.py")) - set(COMMANDS), set())


if __name__ == "__main__":
    unittest.main()
