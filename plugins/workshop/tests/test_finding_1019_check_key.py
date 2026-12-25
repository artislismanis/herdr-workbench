import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_second_check  # noqa: E402


class CheckKey(test_second_check.Checks):
    def test_a_work_item_named_like_a_check_keeps_its_run(self):
        delivery = self.delivery()
        work_item = type(delivery)(**{**delivery.__dict__, "key": "check-DE-1", "pr": "", "state": "held", "held_as": "wait", "worktree": "/kept/ticket", "cell": "S-low"})
        self.engine.save(work_item)
        self.tick()
        kept = self.engine.store.load("repo", "check-DE-1")
        self.assertEqual((kept.check_of, kept.stands, kept.worktree), ("", "wait", "/kept/ticket"))


if __name__ == "__main__":
    unittest.main()
