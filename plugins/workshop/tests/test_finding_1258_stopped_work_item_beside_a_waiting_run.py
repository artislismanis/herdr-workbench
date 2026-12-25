"""A stopped work item run keeps the `no live run` line, even where a run on its PR waits on you."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_focus  # noqa: E402  # the module, so its tests don't run a second time

PR = test_focus.PR


class StoppedWorkItem(test_focus.World):
    def test_a_stopped_work_item_keeps_the_line_beside_a_run_that_waits(self):
        for name, helper in (("draft replies", {"replying": True, "state": "finished"}), ("a question", {"reviewing": True, "state": "held", "held_as": "wait"})):
            with self.subTest(name):
                self.doCleanups()
                self.setUp()
                self.top(pr=PR, stands="stop")
                self.run_("reply-7", pr=PR, **helper)
                self.assertEqual(self.said("top"), "Top item r/1 has no live run: held at build")


if __name__ == "__main__":
    unittest.main()
