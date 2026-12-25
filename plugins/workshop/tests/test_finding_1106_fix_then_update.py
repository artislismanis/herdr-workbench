import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_second_check  # noqa: E402  # the module, so its tests don't run a second time
from workshop.engine_base import MERGING  # noqa: E402
from workshop.merging import update  # noqa: E402

URL = test_second_check.URL


class FixThenUpdate(test_second_check.Checks):
    def test_the_safe_of_a_conflict_fix_counts_after_one_more_update_from_the_base(self):
        self.delivery(stands="finished")
        self.tools.heads = ["fix"]
        self.tick()
        self.report(test_second_check.SAFE)
        fixed = {"approved": "one", "from": "fix", "fixed": "fix", "fixing": "conflict-9", "ready": True, "lead": True, "run": "", "base": "b1", "branch": "main", "rounds": 0, "since": 0.0, "checks": ["ci"]}
        self.engine.store.write(MERGING, {URL: fixed})
        update(self.engine, "repo", URL, "fix", [], {"behind": 1, "base": "b2", "branch": "main", "mergeable": "MERGEABLE"}, fixed, "", self.cfg)
        self.tools.parented = {"two": ["fix", "b2"]}
        self.now += 3600  # past the wait for the checks of an update
        self.assertEqual(test_second_check.Lands.merged(self, head="two"), [(URL, "two")])


if __name__ == "__main__":
    unittest.main()
