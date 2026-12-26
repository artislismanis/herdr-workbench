import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_reconcile import CFG, DEVIATION, OLD, Reconcile  # noqa: E402

from workshop import reconcile  # noqa: E402
from workshop.sources import WorkItem, noted  # noqa: E402


class PartPrepWorkItemApplied(Reconcile):
    def test_a_note_applied_to_a_part_whose_only_run_is_prep_reaches_the_next_look(self):
        # A part planned in a `prep-` run, with no build run yet, is judged by the `work-item.md` of that run.
        # Once you apply a card, the note is on its work item, and the next look must see it there, as the base did when it read the body.
        self.tracker.bodies["DE-2"] = "See the design."
        both = mock.patch.object(self.source, "get", lambda key: WorkItem(key, "Title", self.tracker.bodies[key.removeprefix("prep-")]))  # the engine's tracker and reconcile's hold one body
        both.start()
        self.addCleanup(both.stop)
        self.tracker.note = lambda key, origin, text: (self.tracker.notes.append((key, origin, text)), self.tracker.bodies.__setitem__(key, noted(self.tracker.bodies[key], origin, text)))  # a note lands in the body, as on a real tracker
        prep = self.run_of("prep-DE-2", stands="finished")
        (self.store.files(prep) / "work-item.md").write_text(f"See the design. {OLD}\n", encoding="utf-8")
        self.merge()
        self.look(DEVIATION)
        self.assertEqual([c["sibling"] for c in self.cards()], ["repo/DE-2"])
        reconcile.decide(self.engine, CFG, "apply", "1")
        self.assertIn("Call `Table.read`.", self.tracker.bodies["DE-2"])
        self.assertIn("Call `Table.read`.", reconcile.text_of(self.engine, CFG, "repo", "DE-2", self.store.read("workstreams/repo--DE-1/record.json"), "repo/DE-1"))


def load_tests(loader, tests, pattern):  # only the new test, not every test of the class it reuses
    return unittest.TestSuite([PartPrepWorkItemApplied("test_a_note_applied_to_a_part_whose_only_run_is_prep_reaches_the_next_look")])


if __name__ == "__main__":
    unittest.main()
