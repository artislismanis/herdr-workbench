import isolation  # noqa: F401
import unittest

import test_escaped


class LaterRun(unittest.TestCase):
    setUp, commit, log, ran = test_escaped.Escaped.setUp, test_escaped.Escaped.commit, test_escaped.Escaped.log, test_escaped.Escaped.ran
    event = staticmethod(test_escaped.Escaped.event)

    def test_a_later_runs_work_item_never_goes_into_the_case(self):
        self.log(self.why, self.event("claimed"))
        (self.folder / "work-item.md").write_text("# 7: Count the lines\n\nsplitlines() broke on U+2028, so redo it.\n")
        _, said = self.ran(test_escaped.PR)
        briefs = [path.read_text() for path in self.root.glob("held-drafts/*/run/work-item.md")]
        self.assertFalse([brief for brief in briefs if "so redo it" in brief], said)
