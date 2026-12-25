import isolation  # noqa: F401

import unittest

import test_without_me as without_me
from workshop.shell import ToolError


class RollbackLabel(unittest.TestCase):
    def test_a_failed_queue_keeps_the_label_a_part_already_had(self):
        case = without_me.Queue("setUp")
        case.setUp()
        self.addCleanup(case.doCleanups)
        held = case.split("size-s", "risk-low", "ai", person=True)  # labelled by hand, in a status the timer skips

        def move(key, to):
            if key == "8":
                raise ToolError("no such move")

        case.work_items.move = move
        case.work_items.tag = lambda key, label: held[key].append(label) if label not in held[key] else None  # a work item holds a label once
        with self.assertRaisesRegex(ToolError, "no such move"):
            without_me.queue(case.engine, case.cfg(None), "repo/7")
        self.assertEqual(["ai" in held[key] for key in ("7", "8")], [False, True])


if __name__ == "__main__":
    unittest.main()
