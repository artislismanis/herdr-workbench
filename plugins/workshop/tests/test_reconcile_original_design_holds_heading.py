import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_reconcile import OLD, Reconcile  # noqa: E402

from workshop import workstreams  # noqa: E402
from workshop.sources import prepared, summary_of, wiki  # noqa: E402


def design(heading):
    """A signed-off design with `###` headings only, whose code block shows a work item's own heading, then a sentence about the code."""
    return f"### Approach\n\nThe work item then reads:\n\n```markdown\n## {heading}\n```\n\n{OLD}\n"


class OriginalDesignHoldsHeading(Reconcile):
    def check(self, text, body, quote):
        workstreams.split(self.store, "repo", [("DE-1", ""), ("DE-2", "DE-1"), ("DE-3", "")], text)
        self.tracker.bodies["DE-1"] = body
        self.merge("DE-3")
        self.look({"entries": [{"kind": "interface", "text": "`Table.load` is now `Table.read`."}], "proposals": [{"sibling": "repo/DE-1", "quote": quote, "change": "Call `Table.read`.", "entry": 1}]})
        self.assertEqual(len(self.tools.asked), 1)  # the look ran
        self.assertEqual(self.cards(), [])  # the original doesn't build on DE-3, so no sentence of its design may pass the quote guard for it

    def test_a_github_design_that_shows_a_requirements_heading_is_cut_whole(self):
        text = design("Requirements")
        self.check(text, prepared("Add a table.", "Design", text), OLD)

    def test_a_github_design_with_a_summary_that_shows_a_requirements_heading_is_cut_whole(self):
        # PrepareSource.publish, GitHub with a summary
        text = "### Summary\n\nA table and its reader.\n\n" + design("Requirements")
        self.check(text, prepared("Add a table.", "Design", f"{summary_of(text)}\n\n<details>\n<summary>The full design</summary>\n\n{text.strip()}\n\n</details>"), OLD)

    def test_a_jira_design_that_shows_a_requirements_heading_is_cut_whole(self):
        text = design("Requirements")
        self.check(text, prepared("Add a table.", "Design", text, "h2. ", wiki), wiki(OLD))

    def test_a_github_design_that_shows_an_original_work_item_heading_is_cut_whole(self):
        text = design("Original ticket")
        self.check(text, prepared("Add a table.", "Design", text), OLD)


def load_tests(loader, tests, pattern):  # only the new tests, not every test of the class they reuse
    return unittest.TestSuite([OriginalDesignHoldsHeading(n) for n in loader.getTestCaseNames(OriginalDesignHoldsHeading) if n in OriginalDesignHoldsHeading.__dict__])


if __name__ == "__main__":
    unittest.main()
