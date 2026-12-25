import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_reconcile import OLD, Reconcile  # noqa: E402

from workshop import workstreams  # noqa: E402
from workshop.sources import prepared, summary_of, wiki  # noqa: E402

SHOWN = "```markdown\n## What the work items before it agreed\n```"  # a design about workshop's own briefs shows this line in a code block
BEFORE = f"### Approach\n\n{OLD}\n\nThe brief then reads:\n\n{SHOWN}\n"  # the sentence comes first, then the line
AFTER = f"### Approach\n\nThe brief then reads:\n\n{SHOWN}\n\n{OLD}\n"


class DesignHoldsAgreedHeading(Reconcile):
    def check(self, sibling, landed, quote, cards):
        self.merge(landed)
        self.look({"entries": [{"kind": "interface", "text": "`Table.load` is now `Table.read`."}], "proposals": [{"sibling": sibling, "quote": quote, "change": "Call `Table.read`.", "entry": 1}]})
        self.assertEqual(len(self.tools.asked), 1)  # the look ran
        self.assertEqual([c["sibling"] for c in self.cards()], cards)

    def split(self, design):
        workstreams.split(self.store, "repo", [("DE-1", ""), ("DE-2", "DE-1"), ("DE-3", "")], design)

    def brief(self, key, design):
        """A brief as `_write_brief` lays it out: the work item, then the design, then what the blockers agreed."""
        run = self.run_of(key)
        text = f"# {key}: Title\n\nSee the design.\n\n## The design this work item comes from\n\nThis work item builds one part of the design of DE-1, as signed off.\n\n{design.strip()}\n\n## What the work items before it agreed\n\nThis work item is blocked by the work items below.\n\n### DE-0\n\nPass the slug through.\n"
        (self.store.files(run) / "work-item.md").write_text(text, encoding="utf-8")

    def test_the_originals_design_is_cut_whole_on_github(self):
        self.split(BEFORE)
        self.tracker.bodies["DE-1"] = prepared("Add a table.", "Design", BEFORE)
        self.check("repo/DE-1", "DE-3", OLD, [])

    def test_the_originals_design_is_cut_whole_on_github_with_a_summary(self):
        text = f"### Summary\n\nA table and its reader.\n\n{BEFORE}"
        self.split(text)
        self.tracker.bodies["DE-1"] = prepared("Add a table.", "Design", f"{summary_of(text)}\n\n<details>\n<summary>The full design</summary>\n\n{text.strip()}\n\n</details>")
        self.check("repo/DE-1", "DE-3", OLD, [])

    def test_the_originals_design_is_cut_whole_on_jira(self):
        self.split(BEFORE)
        self.tracker.bodies["DE-1"] = prepared("Add a table.", "Design", BEFORE, "h2. ", wiki)
        self.check("repo/DE-1", "DE-3", wiki(OLD), [])

    def test_a_part_that_doesnt_build_on_the_landed_one_loses_the_whole_design_in_its_brief(self):
        self.split(BEFORE)
        self.brief("DE-3", BEFORE)
        self.check("repo/DE-3", "DE-1", OLD, [])

    def test_a_part_that_builds_on_the_landed_one_keeps_the_whole_design_in_its_brief(self):
        self.split(AFTER)
        self.brief("DE-2", AFTER)
        self.check("repo/DE-2", "DE-1", OLD, ["repo/DE-2"])

    def test_what_the_blockers_agreed_is_still_cut(self):
        self.split(AFTER)
        self.brief("DE-2", AFTER)
        self.check("repo/DE-2", "DE-1", "Pass the slug through.", [])


def load_tests(loader, tests, pattern):  # only the new tests, not every test of the class they reuse
    return unittest.TestSuite([DesignHoldsAgreedHeading(n) for n in loader.getTestCaseNames(DesignHoldsAgreedHeading) if n in DesignHoldsAgreedHeading.__dict__])


if __name__ == "__main__":
    unittest.main()
