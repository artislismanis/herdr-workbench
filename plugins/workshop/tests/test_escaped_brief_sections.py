import isolation  # noqa: F401
import unittest

import test_escaped


class BriefSections(unittest.TestCase):
    setUp, commit, log, ran, made = test_escaped.Escaped.setUp, test_escaped.Escaped.commit, test_escaped.Escaped.log, test_escaped.Escaped.ran, test_escaped.Escaped.made
    event = staticmethod(test_escaped.Escaped.event)

    def test_what_workshop_adds_after_the_comments_stays_in_the_ticket(self):
        marked = "\nThe tracker marks this ticket a bug.\n"
        before = "\n## What the tickets before it agreed\n\nThis ticket is blocked by the tickets below. Work one of them hands to this ticket is in scope here.\n\n### 6\n\nCount U+2028 too.\n"
        (self.folder / "brief.md").write_text(f"{test_escaped.BRIEF}{marked}{before}")
        brief = (self.made() / "run" / "brief.md").read_text()
        self.assertNotIn("it broke prod", brief)
        self.assertIn("The tracker marks this ticket a bug.", brief)
        self.assertIn("Count U+2028 too.", brief)
