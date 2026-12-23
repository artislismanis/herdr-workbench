"""An answer or a resume that drops a closed ticket's run still removes its empty branch after the hourly look."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_leftovers as leftovers_tests  # noqa: E402
from test_engine_dropping import git  # noqa: E402


class AnswerAfterTheLook(leftovers_tests.ClosedTickets):
    locals().update(dict.fromkeys((name for name in dir(leftovers_tests.ClosedTickets) if name.startswith("test_"))))  # its tests run in their own file

    def dropped_by(self, command):
        self.run_7()
        self.look()
        run = command(self.left())
        self.assertEqual((run.landed, git(self.repo, "branch", "--list", "workshop/7")), ("dropped", ""))

    def test_an_answer_removes_a_branch_with_no_work(self):
        self.dropped_by(lambda run: self.engine.answer(run, "go"))

    def test_a_resume_removes_a_branch_with_no_work(self):
        self.dropped_by(lambda run: self.engine.resume(run, person=True))


if __name__ == "__main__":
    unittest.main()
