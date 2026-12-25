import isolation  # noqa: F401

import unittest

import test_without_me as without_me


class ClosedPart(unittest.TestCase):
    def test_queue_leaves_a_closed_part_alone(self):
        case = without_me.Queue("setUp")
        case.setUp()
        self.addCleanup(case.doCleanups)
        held = case.split("size-s", "risk-low", person=True)
        moved = []
        case.work_items.move = lambda key, to: moved.append(key)
        case.work_items.closed = lambda key: key == "8"
        without_me.queue(case.engine, case.cfg(None), "repo/7")
        self.assertEqual((moved, "ai" in held["8"]), (["7"], False))


if __name__ == "__main__":
    unittest.main()
