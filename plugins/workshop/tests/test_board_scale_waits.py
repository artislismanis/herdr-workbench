import isolation  # noqa: F401
import io
import time
import unittest
from unittest import mock

import test_board_scale


class Waits(unittest.TestCase):
    """A suite run on every core makes a test wait for a processor, which says nothing about the board."""

    def test_a_wait_for_a_processor_does_not_fail_the_tab_switch_test(self):
        real = test_board_scale.Drawing.switch

        def waited(case):
            real(case)
            time.sleep(0.06)

        timed = test_board_scale.Drawing("test_a_tab_switch_with_a_grown_log_is_quick")
        with mock.patch.object(test_board_scale.Drawing, "switch", waited):
            result = unittest.TextTestRunner(stream=io.StringIO()).run(timed)
        self.assertEqual((result.testsRun, result.failures, result.errors), (1, [], []))
