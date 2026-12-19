import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_reconcile import OLD, Reconcile  # noqa: E402

from workshop import workstreams  # noqa: E402
from workshop.sources import JIRA_ROOM, prepared, shortened, summary_of, wiki  # noqa: E402

SUMMED = f"### Summary\n\nA table and its reader.\n\n### Shape\n\n- {OLD}\n"  # the sentence sits outside the summary, so only the full design's cut removes it
# A design with no `### Summary` too long for a Jira description: publish cuts it short at a heading and attaches the rest.
LONG = f"### Approach\n\n{OLD}\n\n" + "".join(f"### Part {n}\n\n" + "More of the design. " * 60 + "\n\n" for n in range(40))


class OriginalDesignFormCut(Reconcile):
    def check(self, quote):
        self.merge("DE-3")
        self.look({"entries": [{"kind": "interface", "text": "`Table.load` is now `Table.read`."}], "proposals": [{"sibling": "repo/DE-1", "quote": quote, "change": "Call `Table.read`.", "entry": 1}]})
        self.assertEqual(self.cards(), [])  # the original doesn't build on DE-3, so no design sentence may pass the quote guard for it
        self.assertNotIn(quote, self.tools.asked[0]["prompt"].split('<sibling ref="repo/DE-1">')[1].split("</sibling>")[0])

    def test_a_github_originals_design_is_cut_after_a_web_edit_turned_its_line_ends_to_crlf(self):
        workstreams.split(self.store, "repo", [("DE-1", ""), ("DE-2", "DE-1"), ("DE-3", "")], SUMMED)
        # PrepareSource.publish, GitHub with a summary, then a person edits the issue on the web: GitHub hands the body back with CRLF (sources.prepared)
        body = prepared("Add a table.", "Design", f"{summary_of(SUMMED)}\n\n<details>\n<summary>The full design</summary>\n\n{SUMMED.strip()}\n\n</details>")
        self.tracker.bodies["DE-1"] = body.replace("\n", "\r\n")
        self.check(OLD)

    def test_a_long_jira_design_cut_short_on_the_original_is_cut_too(self):
        workstreams.split(self.store, "repo", [("DE-1", ""), ("DE-2", "DE-1"), ("DE-3", "")], LONG)
        # PrepareSource.publish, Jira with no summary and a design over JIRA_ROOM
        room = JIRA_ROOM - len(prepared("Add a table.", "Design", "", "h2. ", wiki))
        self.assertGreater(len(wiki(LONG)), room)
        self.tracker.bodies["DE-1"] = prepared("Add a table.", "Design", shortened(wiki(LONG), room, "design.md"), "h2. ")
        self.assertIn(wiki(OLD), self.tracker.bodies["DE-1"])
        self.check(wiki(OLD))


def load_tests(loader, tests, pattern):  # only the new tests, not every test of the class they reuse
    return unittest.TestSuite([OriginalDesignFormCut(n) for n in ("test_a_github_originals_design_is_cut_after_a_web_edit_turned_its_line_ends_to_crlf", "test_a_long_jira_design_cut_short_on_the_original_is_cut_too")])


if __name__ == "__main__":
    unittest.main()
