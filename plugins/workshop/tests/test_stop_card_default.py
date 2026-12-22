import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine import REVIEW_CALL  # noqa: E402,F401
from test_board_keys import Keys  # noqa: E402
from board_fakes import run  # noqa: E402
from workshop.engine_base import REFUSED  # noqa: E402


class DefaultRow(Keys):
    def test_a_stop_with_no_options_of_its_own_does_not_open_on_drop_it(self):
        found = run("1", "waiting", step=0, reason=f"Dev asks: may I run it? {REFUSED}\n- git push")
        found.pipeline = {"name": "x", "steps": [{"id": "plan", "kind": "agent"}]}
        self.store.save(found)
        self.board.seen = None
        self.board.reload()
        self.board.press(ord("a"))
        self.assertNotEqual(self.board.asking.options[0][0], "Drop it")
        self.board.press(10)
        self.assertNotEqual(self.board.asking.question if self.board.asking else "", "Drop 1?")


if __name__ == "__main__":
    unittest.main()
