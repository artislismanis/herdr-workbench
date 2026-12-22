import isolation  # noqa: F401
import io
import time
import unittest
from unittest import mock

import test_board_scale


class Load(unittest.TestCase):
    """Workers that share a processor stretch CPU time, which says nothing about the board."""

    def test_a_shared_processor_does_not_fail_the_tab_switch_test(self):
        real = time.process_time
        timed = test_board_scale.Drawing("test_a_tab_switch_with_a_grown_log_is_quick")
        with mock.patch.object(time, "process_time", lambda: real() * 4):
            result = unittest.TextTestRunner(stream=io.StringIO()).run(timed)
        self.assertEqual((result.testsRun, result.failures, result.errors), (1, [], []))
