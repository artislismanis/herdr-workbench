"""The pick of the Principal reaches the other run as the Principal's word, never as a person's."""
import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_plan_clash import OURS, Clashes  # noqa: E402
from workshop.features import note  # noqa: E402


class LeadNote(Clashes):
    def test_the_pick_of_the_lead_is_not_passed_off_as_a_person(self):
        self.clashing()
        self.says(pick="DE-2")
        with mock.patch.object(note, "deliver"):
            self.look()
        other = self.load("DE-1")
        answers = (self.engine.store.files(other) / "answers.md").read_text(encoding="utf-8")
        self.assertIn(OURS, answers)
        self.assertNotIn("A person", answers)
        for step in ("build", "ai-review"):
            with self.subTest(step=step):
                self.assertNotIn("A person", note.prompt_added(self.engine, other, {"id": step, "kind": "agent"}))


if __name__ == "__main__":
    unittest.main()
