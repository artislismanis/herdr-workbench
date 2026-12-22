"""A ticket with no size or risk on the board: its row, the count, the detail and the snooze."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from board_acceptance_world import AN_HOUR, DELIVERY, WIDTH, World  # noqa: E402

from workshop.store import UNRATED  # noqa: E402

REF = ("#ticket", "r/7")
WHY = "7 has no risk: the risk read gave no answer in the shape asked for"


class Unrated(World):
    def setUp(self):
        super().setUp()
        self.store.write(UNRATED, {"r/7": {"why": WHY, "since": "2026-12-22T10:00:00Z", "retry_at": 0}})

    def test_it_is_a_row_under_needs_you_and_in_the_count(self):
        board = self.board()
        self.assertIn(REF, self.waiting_on(board, DELIVERY) + [line.ref for line in self.listing(board, DELIVERY)])
        self.assertEqual(self.count(board, "Delivery"), 1)

    def test_its_detail_says_why_in_full_even_for_an_open_ticket(self):
        board = self.board()
        board.snapshot = {"repos": {"r": {"items": [{"key": "7", "title": "T", "labels": [], "queued": True, "url": "u", "column": "queued"}]}}}
        board.unrated = self.store.read(UNRATED)
        self.assertIn(WHY, " ".join(line.text.strip() for line in board.detail(REF, 200)))

    def test_z_puts_it_aside(self):
        self.snooze(self.board(), DELIVERY, REF, AN_HOUR)
        self.assertEqual(self.count(self.board(), "Delivery"), 0)


if __name__ == "__main__":
    unittest.main()
