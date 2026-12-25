import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_reconcile import OLD, Reconcile  # noqa: E402

from workshop import workstreams  # noqa: E402
from workshop.sources import prepared  # noqa: E402

DESIGN = "### Approach\n\nAdd a table and its reader.\n"  # the signed-off design, which says nothing of `Table.load`
OWN = f"## Design\n\nOur own notes from the issue template.\n\n## Acceptance criteria\n\n- {OLD}\n"  # a person's work item, with a `## Design` heading of their own, then text that isn't design


class SiblingOwnDesignHeading(Reconcile):
    def check(self, sibling, body):
        workstreams.split(self.store, "repo", [("DE-1", ""), ("DE-2", "DE-1"), ("DE-3", "")], DESIGN)
        self.tracker.bodies["DE-1"] = prepared("Add a table.", "Design", DESIGN)  # the original, as sign-off left it
        self.tracker.bodies[sibling] = body
        self.merge("DE-3")
        self.look({"entries": [{"kind": "interface", "text": "`Table.load` is now `Table.read`."}], "proposals": [{"sibling": f"repo/{sibling}", "quote": OLD, "change": "Call `Table.read`.", "entry": 1}]})
        self.assertEqual(len(self.tools.asked), 1)  # the look ran, so no card means the quote guard dropped the proposal
        self.assertEqual([c["sibling"] for c in self.cards()], [f"repo/{sibling}"])  # the sentence is the sibling's own, not the design's, so it is still shown and passes the quote guard

    def test_a_part_with_its_own_design_heading_keeps_what_follows_it(self):
        self.check("DE-2", f"Part two.\n\n{OWN}")

    def test_the_original_with_a_design_heading_in_its_own_work_item_keeps_what_follows_it(self):
        self.check("DE-1", prepared(f"Add a table.\n\n{OWN}", "Design", DESIGN))

    def test_the_originals_own_design_heading_is_left_whole_up_to_a_requirements_heading_too(self):
        self.check("DE-1", prepared(f"Add a table.\n\n## Design\n\n{OLD}\n\n## Requirements\n\nOurs too.", "Design", DESIGN))


def load_tests(loader, tests, pattern):
    return unittest.TestSuite([SiblingOwnDesignHeading(n) for n in ("test_a_part_with_its_own_design_heading_keeps_what_follows_it", "test_the_original_with_a_design_heading_in_its_own_work_item_keeps_what_follows_it", "test_the_originals_own_design_heading_is_left_whole_up_to_a_requirements_heading_too")])


if __name__ == "__main__":
    unittest.main()
