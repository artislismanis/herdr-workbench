"""Two events that differ in a number a person or an agent wrote are two things, so a lead is told of both."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_lead_wait import Wait  # noqa: E402


class EventNumbers(Wait):
    def answered(self, choice):
        self.event("decided", 0, decision=1, ask="Which option?", choice=choice, via="card")

    def test_a_second_answer_with_another_number_is_told(self):
        self.later(1, lambda: self.answered("option 1"))
        self.wait()
        self.later(1, lambda: self.answered("option 2"))
        self.ends()
        self.assertIn('with "option 2"', self.wait())

    def test_two_answers_read_at_once_are_both_told(self):
        self.later(1, lambda: (self.answered("option 1"), self.answered("option 2")))
        said = self.wait()
        self.assertIn('with "option 1"', said)
        self.assertIn('with "option 2"', said)

    def test_a_new_question_with_another_number_is_told(self):
        self.later(1, lambda: self.waiting(reason="May I delete 2 files?"))
        self.wait()
        self.later(1, lambda: self.waiting(reason="May I delete 40 files?"))
        self.ends()
        self.assertIn("May I delete 40 files?", self.wait())


if __name__ == "__main__":
    unittest.main()
