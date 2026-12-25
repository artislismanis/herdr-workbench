import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_reconcile import CFG, DEVIATION, OLD, Reconcile  # noqa: E402

from workshop import workstreams  # noqa: E402
from workshop.shell import ToolError  # noqa: E402

DESIGN = f"The design. {OLD}"
AGREED = "Blocker said to pass the slug through."
NO_ENTRY = {"entries": [{"kind": "scope", "text": "Moved."}], "proposals": []}
ORDER = {"entries": [{"kind": "order", "text": "Land first."}], "proposals": []}


def brief(body="See the design.", design=DESIGN, agreed=""):
    """A brief in the layout of `_write_brief`: the work item, then the design, then what the blockers agreed."""
    text = f"# DE: Title\n\n{body}\n\n## The design this work item comes from\n\nThis work item builds one part of the design of DE-1, as signed off.\n\n{design}\n"
    return text + (f"\n## What the work items before it agreed\n\nThis work item is blocked by the work items below.\n\n### DE-0\n\n{agreed}\n" if agreed else "")


class Shown(Reconcile):
    def setUp(self):
        super().setUp()
        workstreams.split(self.store, "repo", [("DE-1", ""), ("DE-2", "DE-1"), ("DE-3", "")], DESIGN)

    def write(self, key, text, **fields):
        run = self.run_of(key, **fields)
        (self.store.files(run) / "work-item.md").write_text(text, encoding="utf-8")
        return run

    def quoting(self, sibling, quote=OLD):
        return {"entries": DEVIATION["entries"], "proposals": [{"sibling": sibling, "quote": quote, "change": "Call `Table.read`.", "entry": 1}]}

    def test_a_part_that_doesnt_build_on_the_landed_one_gets_no_card_for_a_design_sentence(self):
        self.write("DE-3", brief())
        self.merge()
        self.look(self.quoting("repo/DE-3"))
        self.assertEqual(self.cards(), [])

    def test_a_part_that_builds_on_the_landed_one_gets_its_card_for_a_design_sentence(self):
        self.write("DE-2", brief())
        self.merge()
        self.look(self.quoting("repo/DE-2"))
        self.assertEqual([c["sibling"] for c in self.cards()], ["repo/DE-2"])

    def test_what_the_work_items_before_it_agreed_is_never_shown_or_quotable(self):
        self.write("DE-2", brief(agreed=AGREED))
        self.merge()
        self.look(self.quoting("repo/DE-2", AGREED))
        self.assertEqual(self.cards(), [])
        self.assertNotIn(AGREED, self.tools.asked[0]["prompt"])

    def test_a_tracker_body_that_holds_the_design_is_cut_for_a_part_that_doesnt_build_on_the_landed_one(self):
        self.tracker.bodies["DE-3"] = f"Part three.\n\n{DESIGN}"
        self.merge()
        self.look(self.quoting("repo/DE-3"))
        self.assertEqual(self.cards(), [])

    def test_the_split_original_loses_the_design_in_its_body_for_a_part_landing_above_it(self):
        self.tracker.bodies["DE-1"] = f"## Design\n\n{DESIGN}\n"
        self.merge("DE-3")
        self.look(self.quoting("repo/DE-1"))
        self.assertEqual(self.cards(), [])

    def test_the_original_is_matched_by_its_work_item_not_by_its_place_in_the_parts(self):
        # DE-1 has landed, so DE-2 is the first of the parts. Its `prep-` brief must still be read, as it isn't the original.
        self.write("prep-DE-2", brief())
        self.tracker.bodies["DE-2"] = "See the design."  # so a card can only come from its `prep-` brief, which an index match would skip
        self.merge()
        self.look(self.quoting("repo/DE-2"))
        self.assertEqual([c["sibling"] for c in self.cards()], ["repo/DE-2"])


class Rewritten(Reconcile):
    def interface(self, entries=None):
        self.merge()
        self.look(entries or {"entries": DEVIATION["entries"], "proposals": []})

    def brief_of(self, key):
        return (self.store.files(self.store.load("repo", key)) / "work-item.md").read_text(encoding="utf-8")

    def test_an_interface_entry_rewrites_the_brief_of_a_work_item_above_the_landed_one(self):
        self.run_of("DE-2")
        self.interface()
        self.assertIn("## Changes below it", self.brief_of("DE-2"))
        self.assertIn("repo/DE-1, interface: `Table.load` is now `Table.read`.", self.brief_of("DE-2"))
        self.assertTrue(self.store.load("repo", "DE-2").work_item_changed)

    def test_an_order_or_scope_entry_rewrites_nothing(self):
        for entries in (ORDER, NO_ENTRY):
            with self.subTest(kind=entries["entries"][0]["kind"]):
                self.setUp()  # a fresh merge each, as a merge is looked at once
                self.run_of("DE-2")
                asked = len(self.tools.asked)
                self.interface(entries)
                self.assertEqual(len(self.tools.asked), asked + 1)  # the look ran
                self.assertFalse((self.store.files(self.store.load("repo", "DE-2")) / "work-item.md").exists())
                self.assertFalse(self.store.load("repo", "DE-2").work_item_changed)

    def test_a_work_item_not_above_the_landed_one_and_a_landed_work_item_are_left_alone(self):
        self.run_of("DE-3")
        self.run_of("DE-2", landed=True)
        self.interface()
        self.assertFalse(self.store.load("repo", "DE-3").work_item_changed)
        self.assertFalse(self.store.load("repo", "DE-2").work_item_changed)

    def test_a_part_whose_run_is_keyed_prep_is_rewritten_too(self):
        self.run_of("prep-DE-2")
        self.interface()
        self.assertIn("## Changes below it", self.brief_of("prep-DE-2"))
        self.assertTrue(self.store.load("repo", "prep-DE-2").work_item_changed)

    def test_a_tracker_read_that_fails_leaves_the_look_marked_looked_and_the_other_briefs_written(self):
        self.run_of("DE-2")
        workstreams.split(self.store, "repo", [("DE-1", ""), ("DE-2", "DE-1"), ("DE-4", "DE-1"), ("DE-3", "")], "The design.")
        self.tracker.bodies["DE-4"] = "Part four."
        self.run_of("DE-4")
        real = self.source.get
        self.source.get = lambda key: (_ for _ in ()).throw(ToolError("tracker down")) if key == "DE-2" else real(key)
        self.interface()
        self.source.get = real
        self.assertEqual(len(self.tools.asked), 1)
        self.look()
        self.assertEqual(len(self.tools.asked), 1)  # looked: not asked again
        self.assertIn("check_failed", [e["type"] for e in self.store.history() if (e.get("repo"), e.get("key")) == ("repo", "DE-2")])
        self.assertTrue(self.store.load("repo", "DE-4").work_item_changed)
        self.assertFalse(self.store.load("repo", "DE-2").work_item_changed)


def load_tests(loader, tests, pattern):  # only the new tests, not every test of the class they reuse
    return unittest.TestSuite([case(name) for case in (Shown, Rewritten) for name in loader.getTestCaseNames(case) if name in case.__dict__])


if __name__ == "__main__":
    unittest.main()
