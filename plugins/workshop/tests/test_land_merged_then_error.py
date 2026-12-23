"""A merge that went through, though the call failed, is no failed merge."""

import isolation  # noqa: F401
import unittest

import test_land
from workshop.engine_base import DROPPED
from workshop.shell import ToolError


class MergedThenError(test_land.Lands):
    def test_it_is_recorded_as_landed(self):
        def merge(url, admin, sha):
            self.tools.pr["state"] = "MERGED"
            raise ToolError("gh pr merge failed: HTTP 502")

        self.tools.merge = merge
        self.tick()
        self.assertEqual((self.tools.notes, self.engine.store.read(DROPPED), [e["pr"] for e in self.kinds("landed_by_tick")]), ([], {}, [test_land.URL]))


for name in [name for name in dir(test_land.Lands) if name.startswith("test_")]:
    setattr(MergedThenError, name, None)  # its tests run in test_land.py


if __name__ == "__main__":
    unittest.main()
