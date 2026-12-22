import isolation  # noqa: F401
import unittest

import workshop.engine  # noqa: F401
import test_board_keys
from board_fakes import run
from workshop.engine_base import MERGES, REFUSED


class MergeMark(unittest.TestCase):
    setUp = test_board_keys.Keys.setUp

    def opened(self, found):
        (self.store.files(found) / MERGES).write_text("https://github.com/o/r/pull/9\n", encoding="utf-8")
        self.board.seen = None
        self.board.reload()
        self.board.press(ord("a"))
        return [label for label, _, _ in self.board.asking.options]

    def test_a_merge_nobody_recommended_has_no_recommended_mark(self):
        with self.subTest("a question with no options of its own"):
            found = run("1", "waiting", step=0, reason=f"Dev asks: may I merge these? {REFUSED}\n- git push")
            found.pipeline = {"name": "x", "steps": [{"id": "plan", "kind": "agent"}]}
            self.store.save(found)
            self.assertEqual([label for label in self.opened(found) if "(recommended)" in label], [])
            self.assertFalse(self.board.asking.recommended)
            self.board.press(27)
        with self.subTest("a failed step"):
            found = run("1", "parked", step=1, reason="The verify step failed.")
            self.store.save(found)
            self.assertEqual(self.opened(found)[0].split(": ")[0], "Run it again (recommended)")
            self.board.press(27)
        with self.subTest("a gate"):
            self.assertEqual(self.opened(test_board_keys.Keys.at_gate(self))[0].split(": ")[0], "Start building (recommended)")

if __name__ == "__main__":
    unittest.main()
