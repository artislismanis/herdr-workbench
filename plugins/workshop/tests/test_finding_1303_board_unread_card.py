"""Words typed at a gate whose proposals can't be read any more never end the board: docs/reference/board.md."""

import isolation  # noqa: F401
import json
import unittest
from unittest import mock

import test_send_to
from workshop.board import Board

PROPOSALS = [{"action": "close", "key": "DE-9", "title": "Old one", "why": "It is done."}]


class UnreadCard(test_send_to.Sends):
    def test_typed_words_never_end_the_board(self):
        for body in ("{broken", "[]"):
            with self.subTest(body):
                self.setUp()
                self.at("decide", "wait", "sweep-docs", reason="1 of 1: Close it?", sweeping="docs")
                file = self.kept() / "proposals.json"
                file.write_text(json.dumps(PROPOSALS), encoding="utf-8")
                (self.kept() / "sweep.md").write_text("Swept.\n", encoding="utf-8")
                board = Board(self.engine, {"repos": {}}, lambda: 1000.0)
                board.reload()
                board.press(ord("a"))
                self.assertIsNotNone(board.asking)
                for letter in "Keep it":
                    board.press(ord(letter))
                file.write_text(body, encoding="utf-8")
                with mock.patch("workshop.board.threading.Thread"):
                    try:
                        going = board.press(10)
                    except (ValueError, IndexError) as failed:
                        self.fail(f"the board ended with {type(failed).__name__}: {failed}")
                self.assertTrue(going)


for name in [name for name in dir(test_send_to.Sends) if name.startswith("test_")]:
    setattr(UnreadCard, name, None)  # its tests run in test_send_to.py


if __name__ == "__main__":
    unittest.main()
