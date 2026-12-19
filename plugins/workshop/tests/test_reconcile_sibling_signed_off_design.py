import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_reconcile import OLD, Reconcile  # noqa: E402

from workshop import workstreams  # noqa: E402
from workshop.sources import prepared, wiki  # noqa: E402

SHARED = "### Approach\n\nAdd a table and its reader.\n"  # the split's design, which says nothing of `Table.load`
OWN = f"### Approach\n\n{OLD}\n"  # the sibling's own signed-off design


class SiblingSignedOffDesign(Reconcile):
    def check(self, body, quote):
        workstreams.split(self.store, "repo", [("DE-1", ""), ("DE-2", "DE-1"), ("DE-3", "")], SHARED)
        self.tracker.bodies["DE-1"] = prepared("Add a table.", "Design", SHARED)  # the original, as sign-off left it
        self.tracker.bodies["DE-2"] = body
        self.merge("DE-3")
        self.look({"entries": [{"kind": "interface", "text": "`Table.load` is now `Table.read`."}], "proposals": [{"sibling": "repo/DE-2", "quote": quote, "change": "Call `Table.read`.", "entry": 1}]})
        self.assertEqual(len(self.tools.asked), 1)  # the look ran, so no card means the quote guard dropped the proposal
        self.assertEqual([c["sibling"] for c in self.cards()], ["repo/DE-2"])  # only the split original's design section is cut, so a sibling that isn't the original keeps its own

    def test_a_part_keeps_its_own_signed_off_design(self):
        self.check(prepared("Part two.", "Design", OWN), OLD)

    def test_a_part_keeps_its_own_signed_off_design_on_jira(self):
        self.check(prepared("Part two.", "Design", OWN, "h2. ", wiki), wiki(OLD))


def load_tests(loader, tests, pattern):
    return unittest.TestSuite([SiblingSignedOffDesign(n) for n in ("test_a_part_keeps_its_own_signed_off_design", "test_a_part_keeps_its_own_signed_off_design_on_jira")])


if __name__ == "__main__":
    unittest.main()
