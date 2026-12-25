import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_reconcile import OLD, Reconcile  # noqa: E402

from workshop import workstreams  # noqa: E402
from workshop.sources import prepared, wiki  # noqa: E402

TOKEN = "ghp_" + "a1B2c3D4e5F6" * 3  # made up, in the shape `leaks` looks for
DESIGN = f"### Approach\n\n{OLD}\n\nSign in with {TOKEN}.\n"


class OriginalWithheldDesign(Reconcile):
    def check(self, body, quote, cards):
        self.tracker.bodies["DE-1"] = body
        self.merge("DE-3")
        self.look({"entries": [{"kind": "interface", "text": "`Table.load` is now `Table.read`."}], "proposals": [{"sibling": "repo/DE-1", "quote": quote, "change": "Call `Table.read`.", "entry": 1}]})
        self.assertEqual(len(self.tools.asked), 1)  # the look ran
        self.assertEqual([c["sibling"] for c in self.cards()], cards)

    def split(self):
        kept = workstreams.split(self.store, "repo", [("DE-1", ""), ("DE-2", "DE-1"), ("DE-3", "")], DESIGN)
        self.assertEqual(kept, "a GitHub token")  # so the record leaves the design out, and the work item still has it

    def test_the_originals_design_is_cut_where_the_record_left_it_out(self):
        self.split()
        self.check(prepared("Add a table.", "Design", DESIGN), OLD, [])

    def test_the_originals_design_is_cut_where_the_record_left_it_out_on_jira(self):
        self.split()
        self.check(prepared("Add a table.", "Design", DESIGN, "h2. ", wiki), wiki(OLD), [])


def load_tests(loader, tests, pattern):  # only the new tests, not every test of the class they reuse
    return unittest.TestSuite([OriginalWithheldDesign(n) for n in loader.getTestCaseNames(OriginalWithheldDesign) if n in OriginalWithheldDesign.__dict__])


if __name__ == "__main__":
    unittest.main()
