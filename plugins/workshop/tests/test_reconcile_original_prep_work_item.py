import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_reconcile import OLD, Reconcile  # noqa: E402

from workshop import workstreams  # noqa: E402

SIGNED = {"entries": [{"kind": "interface", "text": "`Table.load` is now `Table.read`."}], "proposals": [{"sibling": "repo/DE-1", "quote": OLD, "change": "Call `Table.read`.", "entry": 1}]}


class OriginalPrepWorkItem(Reconcile):
    def test_the_originals_planning_rounds_work_item_is_not_read(self):
        # The original of a split is planned in a `prep-` run, whose `work-item.md` is the work item as it was before the talk.
        # Sign-off then writes the design into its tracker body. A part landing above it doesn't change what it relies on, so it gets no card.
        workstreams.split(self.store, "repo", [("DE-1", ""), ("DE-2", "DE-1"), ("DE-3", "")], OLD)
        self.tracker.bodies["DE-1"] = f"## Design\n\n{OLD}\n"
        prep = self.run_of("prep-DE-1", stands="finished")
        (self.store.files(prep) / "work-item.md").write_text("# DE-1: Add a table\n\nAdd a table and a screen that reads it. Planning round only.\n", encoding="utf-8")
        self.merge("DE-3")
        self.look(SIGNED)
        self.assertEqual(self.cards(), [])
        self.assertNotIn("Planning round only.", self.tools.asked[0]["prompt"])


def load_tests(loader, tests, pattern):  # only the new test, not every test of the class it reuses
    return unittest.TestSuite([OriginalPrepWorkItem("test_the_originals_planning_rounds_work_item_is_not_read")])


if __name__ == "__main__":
    unittest.main()
