import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_reconcile import OLD, Reconcile  # noqa: E402

from workshop import workstreams  # noqa: E402
from workshop.sources import prepared, summary_of, wiki  # noqa: E402

# Jira's wiki markup writes a numbered list item as `# item`, and a design's code block may hold a `# comment`: neither is a heading that ends the Design section.
LISTED = f"### Approach\n\n1. Add the table.\n2. Add its reader.\n\n{OLD}\n"
SUMMARY_LISTED = f"### Summary\n\nThe PRs in order:\n\n1. The table.\n2. Its reader.\n\n{OLD}\n\n### Shape\n\nMore of the design.\n"
COMMENTED = f"### Summary\n\nA table and its reader.\n\n### Shape\n\n```python\n# load it\ntable = 1\n```\n\n{OLD}\n"


class OriginalDesignSectionWhole(Reconcile):
    def check(self, design, body, quote):
        workstreams.split(self.store, "repo", [("DE-1", ""), ("DE-2", "DE-1"), ("DE-3", "")], design)
        self.tracker.bodies["DE-1"] = body
        self.merge("DE-3")
        self.look({"entries": [{"kind": "interface", "text": "`Table.load` is now `Table.read`."}], "proposals": [{"sibling": "repo/DE-1", "quote": quote, "change": "Call `Table.read`.", "entry": 1}]})
        self.assertEqual(self.cards(), [])  # the original doesn't build on DE-3, so no sentence of its design may pass the quote guard for it

    def test_a_jira_design_with_a_numbered_list_is_cut_whole(self):
        # PrepareSource.publish, Jira with no summary and a design that fits
        self.check(LISTED, prepared("Add a table.", "Design", LISTED, "h2. ", wiki), wiki(OLD))

    def test_a_jira_summary_with_a_numbered_list_is_cut_whole(self):
        # PrepareSource.publish, Jira with a summary: the summary on the work item, the design attached
        self.check(SUMMARY_LISTED, prepared("Add a table.", "Design", f"{summary_of(SUMMARY_LISTED)}\n\nThe full design is in the attachment design.md.", "h2. ", wiki), wiki(OLD))

    def test_a_github_design_with_a_comment_in_its_code_is_cut_whole(self):
        # PrepareSource.publish, GitHub with a summary, then a web edit turns the line ends to CRLF
        body = prepared("Add a table.", "Design", f"{summary_of(COMMENTED)}\n\n<details>\n<summary>The full design</summary>\n\n{COMMENTED.strip()}\n\n</details>")
        self.check(COMMENTED, body.replace("\n", "\r\n"), OLD)


def load_tests(loader, tests, pattern):  # only the new tests, not every test of the class they reuse
    return unittest.TestSuite([OriginalDesignSectionWhole(n) for n in ("test_a_jira_design_with_a_numbered_list_is_cut_whole", "test_a_jira_summary_with_a_numbered_list_is_cut_whole", "test_a_github_design_with_a_comment_in_its_code_is_cut_whole")])


if __name__ == "__main__":
    unittest.main()
