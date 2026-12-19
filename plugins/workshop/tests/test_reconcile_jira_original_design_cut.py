import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_reconcile import OLD, Reconcile  # noqa: E402

from workshop import workstreams  # noqa: E402
from workshop.sources import prepared, wiki  # noqa: E402

DESIGN = f"### Shape\n\n- {OLD}\n"


class JiraOriginalDesignCut(Reconcile):
    def test_a_jira_originals_design_in_wiki_markup_is_cut_for_a_part_landing_beside_it(self):
        # Sign-off on Jira writes the design into the original's description as wiki markup, while the record keeps the Markdown.
        # The split original doesn't build on DE-3, so no sentence of the design may pass the quote guard for it.
        workstreams.split(self.store, "repo", [("DE-1", ""), ("DE-2", "DE-1"), ("DE-3", "")], DESIGN)
        self.tracker.bodies["DE-1"] = prepared("Add a table.", "Design", DESIGN, "h2. ", wiki)
        quote = wiki(OLD)
        self.assertIn(quote, self.tracker.bodies["DE-1"])  # the body really holds the design, in Jira's form
        self.merge("DE-3")
        self.look({"entries": [{"kind": "interface", "text": "`Table.load` is now `Table.read`."}], "proposals": [{"sibling": "repo/DE-1", "quote": quote, "change": "Call `Table.read`.", "entry": 1}]})
        self.assertEqual(self.cards(), [])
        self.assertNotIn(quote, self.tools.asked[0]["prompt"].split('<sibling ref="repo/DE-1">')[1].split("</sibling>")[0])


def load_tests(loader, tests, pattern):  # only the new test, not every test of the class it reuses
    return unittest.TestSuite([JiraOriginalDesignCut("test_a_jira_originals_design_in_wiki_markup_is_cut_for_a_part_landing_beside_it")])


if __name__ == "__main__":
    unittest.main()
