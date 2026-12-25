import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_reconcile import OLD, Reconcile  # noqa: E402

from workshop import reconcile, sources, workstreams  # noqa: E402
from workshop.sources import JiraSource, prepared, wiki  # noqa: E402

TOKEN = "ghp_" + "a1B2c3D4e5F6" * 3  # made up, in the shape `leaks` looks for
DESIGN = f"### Summary\n\nA table and its reader.\n\n### Approach\n\n{OLD}\n\nSign in with {TOKEN}.\n"
POINTER = "Build only PR 3, from the design of DE-1."
ORIGINAL = prepared("Add a table.", "Design", "A table and its reader.\n\nThe full design is in the attachment design.md.", "h2. ", wiki)  # as publish writes it on Jira
COMMENT = "Keep the old export working."


class WithheldAttachedDesign(Reconcile):
    """Jira attaches the design to the original and to every part, so a brief holds it whole even where the record left it out."""

    def check(self, sibling, landed, description, quote, cards):
        kept = workstreams.split(self.store, "repo", [("DE-1", ""), ("DE-2", "DE-1"), ("DE-3", "")], DESIGN)
        self.assertEqual(kept, "a GitHub token")  # so the record leaves the design out
        jira = JiraSource.__new__(JiraSource)  # its own `get` and `body`, with only Jira's answers faked
        jira.base, jira.auth = "https://jira.test", "none"
        fields = {"summary": "Title", "description": description, "comment": {"comments": [{"author": {"displayName": "Sam"}, "body": COMMENT}]}, "issuetype": {"name": "Task"}, "issuelinks": [], "attachment": [{"filename": "design.md", "content": "https://jira.test/1", "created": "1"}]}
        jira._call = lambda method, path, body=None: {"fields": fields}
        run = self.run_of(sibling)
        with mock.patch.object(sources, "jira_open", lambda req, timeout: DESIGN.encode()), mock.patch.object(reconcile, "make_source", lambda *args: jira):
            with mock.patch.object(self.engine, "source_for", lambda run: jira):
                self.engine._write_work_item(run)
            self.assertIn(OLD, (self.store.files(run) / "work-item.md").read_text(encoding="utf-8"))  # the brief holds the attached design
            self.merge(landed)
            self.look({"entries": [{"kind": "interface", "text": "`Table.load` is now `Table.read`."}], "proposals": [{"sibling": f"repo/{sibling}", "quote": quote, "change": "Call `Table.read`.", "entry": 1}]})
        self.assertEqual(len(self.tools.asked), 1)  # the look ran
        self.assertEqual([c["sibling"] for c in self.cards()], cards)

    def test_a_part_that_doesnt_build_on_the_landed_one_loses_the_attached_design(self):
        self.check("DE-3", "DE-1", POINTER, OLD, [])

    def test_the_original_loses_the_attached_design(self):
        self.check("DE-1", "DE-3", ORIGINAL, OLD, [])

    def test_a_comment_after_the_attached_design_stays(self):
        self.check("DE-3", "DE-1", POINTER, COMMENT, ["repo/DE-3"])


def load_tests(loader, tests, pattern):  # only the new tests, not every test of the class they reuse
    return unittest.TestSuite([WithheldAttachedDesign(n) for n in loader.getTestCaseNames(WithheldAttachedDesign) if n in WithheldAttachedDesign.__dict__])


if __name__ == "__main__":
    unittest.main()
