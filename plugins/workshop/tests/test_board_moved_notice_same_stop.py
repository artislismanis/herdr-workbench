import isolation  # noqa: F401
import curses
import unittest
from unittest import mock

import test_board_moved_stop as moved
from board_fakes import run

RELEASE = {"name": "x", "steps": [{"id": "release", "kind": "gate", "report": "release", "ask": "Right?"}]}


class SameStop(unittest.TestCase):
    setUp = moved.MovedStop.setUp
    opened = moved.MovedStop.opened
    enter = moved.MovedStop.enter

    def saved(self, **fields):
        found = run("1", "waiting", step=0, reason="Right?", pane="w1:p1", worktree="/tmp/w", **fields)
        found.pipeline = RELEASE
        self.store.save(found)

    def test_a_run_left_at_its_gate_is_not_said_to_have_moved(self):
        self.saved()
        self.opened()
        self.board.press(curses.KEY_DOWN)
        self.assertIn("Waiting on data", self.board.asking.options[self.board.choice][0])
        self.enter()
        self.tools.workshop.side_effect = lambda *args: self.saved(on_data=True)
        with mock.patch.object(self.board, "catch_up"):
            self.board.work_through()
        self.board.seen = None
        self.board.reload()  # as the loop does before it opens anything
        self.board.carry_on()
        self.assertNotIn("has moved on", self.board.message)


if __name__ == "__main__":
    unittest.main()
