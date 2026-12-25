import isolation  # noqa: F401

import unittest

import test_without_me as without_me
from workshop.shell import ToolError


class LeadLabelled(unittest.TestCase):
    def test_the_lead_cant_queue_an_unlisted_work_item_that_has_the_label_in_a_skipped_status(self):
        case = without_me.Queue("setUp")
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.on("size-l", "risk-high", "ai")  # labelled by hand
        moved = []
        case.work_items.ready = lambda: []  # held in a status the timer skips
        case.work_items.move = lambda key, to: moved.append(key)
        with self.assertRaisesRegex(ToolError, "7 waits for you"):
            without_me.queue(case.engine, case.cfg(case.TABLE), "repo/7")
        self.assertEqual(moved, [])


if __name__ == "__main__":
    unittest.main()
