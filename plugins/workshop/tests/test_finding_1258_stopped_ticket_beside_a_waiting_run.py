"""A stopped ticket run keeps the `no live run` line, even where a run on its PR waits on you."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_focus  # noqa: E402  # the module, so its tests don't run a second time

PR = test_focus.PR


class StoppedTicket(test_focus.World):
    def test_a_stopped_ticket_keeps_the_line_beside_a_run_that_waits(self):
        for name, helper in (("draft replies", {"replying": True, "status": "done"}), ("a question", {"reviewing": True, "status": "waiting"})):
            with self.subTest(name):
                self.doCleanups()
                self.setUp()
                self.top(pr=PR, status="parked")
                self.run_("reply-7", pr=PR, **helper)
                self.assertEqual(self.said("top"), "Top item r/1 has no live run: fix at implement")


if __name__ == "__main__":
    unittest.main()
