import isolation  # noqa: F401
import io
import unittest
from unittest import mock

import test_board_scale
from workshop import answers, store
from workshop.board import Board
from workshop.store import Log, Store


class Reread(unittest.TestCase):
    """A switch that also reads the whole log is slow, so a test must fail on it every time."""

    def test_a_switch_that_also_reads_the_whole_log_fails_the_parse_test(self):
        real = Board.reload
        reads = {
            "history": lambda path: Store(path.parent).history(),
            "read_jsonl": lambda path: store.read_jsonl(path),
            "read_jsonl from answers": lambda path: answers.read_jsonl(path),
            "a new Log": lambda path: Log(path).read(),
        }
        for how, read in reads.items():

            def reread(board):
                real(board)
                read(board.store.root / "events.jsonl")

            counted = test_board_scale.Drawing("test_a_tab_switch_with_a_grown_log_parses_only_the_new_lines")
            with self.subTest(how=how), mock.patch.object(Board, "reload", reread):
                result = unittest.TextTestRunner(stream=io.StringIO()).run(counted)
                self.assertEqual((result.testsRun, len(result.failures), result.errors), (1, 1, []))
