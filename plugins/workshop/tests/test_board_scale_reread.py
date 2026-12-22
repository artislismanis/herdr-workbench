import isolation  # noqa: F401
import io
import unittest
from unittest import mock

import test_board_scale
from workshop.board import Board


class Reread(unittest.TestCase):
    """A switch that also reads the whole log is slow, so a test must fail on it every time."""

    def test_a_switch_that_also_reads_the_whole_log_fails_the_parse_test(self):
        real = Board.reload

        def reread(board):
            real(board)
            board.store.history()

        counted = test_board_scale.Drawing("test_a_tab_switch_with_a_grown_log_parses_only_the_new_lines")
        with mock.patch.object(Board, "reload", reread):
            result = unittest.TextTestRunner(stream=io.StringIO()).run(counted)
        self.assertEqual((result.testsRun, len(result.failures), result.errors), (1, 1, []))
