import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_reconcile import OLD, Reconcile  # noqa: E402

SIGNED = {"entries": [{"kind": "interface", "text": "`Table.load` is now `Table.read`."}], "proposals": [{"sibling": "repo/DE-1", "quote": OLD, "change": "Call `Table.read`.", "entry": 1}]}


class OriginalPrepBrief(Reconcile):
    def test_the_original_is_judged_by_its_signed_off_text_not_its_planning_rounds_brief(self):
        # The original of a split is planned in a `prep-` run, whose brief is the ticket as it was before the talk.
        # Sign-off then writes the design into its tracker body. Until its own build starts, that body is what holds the design.
        self.tracker.bodies["DE-1"] = f"## Design\n\n{OLD}\n"
        prep = self.run_of("prep-DE-1", status="done")
        (self.store.files(prep) / "brief.md").write_text("# DE-1: Add a table\n\nAdd a table and a screen that reads it.\n", encoding="utf-8")
        self.merge("DE-3")
        self.look(SIGNED)
        self.assertEqual([c["sibling"] for c in self.cards()], ["repo/DE-1"])


def load_tests(loader, tests, pattern):  # only the new test, not every test of the class it reuses
    return unittest.TestSuite([OriginalPrepBrief("test_the_original_is_judged_by_its_signed_off_text_not_its_planning_rounds_brief")])


if __name__ == "__main__":
    unittest.main()
