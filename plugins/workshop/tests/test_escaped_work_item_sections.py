import isolation  # noqa: F401
import unittest

import test_escaped


class WorkItemSections(unittest.TestCase):
    setUp, commit, log, ran, made = test_escaped.Escaped.setUp, test_escaped.Escaped.commit, test_escaped.Escaped.log, test_escaped.Escaped.ran, test_escaped.Escaped.made
    event = staticmethod(test_escaped.Escaped.event)

    def test_what_workshop_adds_after_the_comments_stays_in_the_work_item(self):
        marked = "\nThe tracker marks this work item a bug.\n"
        before = "\n## What the work items before it agreed\n\nThis work item is blocked by the work items below. Work one of them hands to this work item is in scope here.\n\n### 6\n\nCount U+2028 too.\n"
        (self.folder / "work-item.md").write_text(f"{test_escaped.BRIEF}{marked}{before}")
        work_item = (self.made() / "run" / "work-item.md").read_text()
        self.assertNotIn("it broke prod", work_item)
        self.assertIn("The tracker marks this work item a bug.", work_item)
        self.assertIn("Count U+2028 too.", work_item)
