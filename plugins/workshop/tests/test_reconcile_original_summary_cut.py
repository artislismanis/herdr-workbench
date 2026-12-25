import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_reconcile import OLD, Reconcile  # noqa: E402

from workshop import workstreams  # noqa: E402
from workshop.sources import prepared, summary_of, wiki  # noqa: E402

# A signed-off design opens with `### Summary` (grill-design.md, grill-plan.md), and sign-off puts only that summary on the work item in full.
DESIGN = f"### Summary\n\n{OLD}\n\n### Shape\n\n- More of the design.\n"


class OriginalSummaryCut(Reconcile):
    def check(self, quote):
        self.merge("DE-3")
        self.look({"entries": [{"kind": "interface", "text": "`Table.load` is now `Table.read`."}], "proposals": [{"sibling": "repo/DE-1", "quote": quote, "change": "Call `Table.read`.", "entry": 1}]})
        self.assertEqual(self.cards(), [])  # the original doesn't build on DE-3, so no design sentence may pass the quote guard for it
        self.assertNotIn(quote, self.tools.asked[0]["prompt"].split('<sibling ref="repo/DE-1">')[1].split("</sibling>")[0])

    def test_a_github_originals_design_summary_is_cut_for_a_part_landing_beside_it(self):
        workstreams.split(self.store, "repo", [("DE-1", ""), ("DE-2", "DE-1"), ("DE-3", "")], DESIGN)
        # PrepareSource.publish, GitHub with a summary
        self.tracker.bodies["DE-1"] = prepared("Add a table.", "Design", f"{summary_of(DESIGN)}\n\n<details>\n<summary>The full design</summary>\n\n{DESIGN.strip()}\n\n</details>")
        self.check(OLD)

    def test_a_jira_originals_design_summary_is_cut_for_a_part_landing_beside_it(self):
        workstreams.split(self.store, "repo", [("DE-1", ""), ("DE-2", "DE-1"), ("DE-3", "")], DESIGN)
        # PrepareSource.publish, Jira with a summary: the summary in wiki markup, the full design attached
        self.tracker.bodies["DE-1"] = prepared("Add a table.", "Design", f"{summary_of(DESIGN)}\n\nThe full design is in the attachment design.md.", "h2. ", wiki)
        self.assertIn(wiki(OLD), self.tracker.bodies["DE-1"])
        self.check(wiki(OLD))


def load_tests(loader, tests, pattern):  # only the new tests, not every test of the class they reuse
    return unittest.TestSuite([OriginalSummaryCut(n) for n in ("test_a_github_originals_design_summary_is_cut_for_a_part_landing_beside_it", "test_a_jira_originals_design_summary_is_cut_for_a_part_landing_beside_it")])


if __name__ == "__main__":
    unittest.main()
