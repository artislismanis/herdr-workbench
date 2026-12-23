"""A PR the tick marked ready, whose checks then fail, is told."""

import isolation  # noqa: F401
import unittest

import test_land
from workshop.merging import finish_merges


class ReadyThenRed(test_land.Lands):
    def test_a_check_that_fails_after_the_last_wait_is_told_once(self):
        self.tools.mark_ready = lambda work, url: self.tools.pr.update(isDraft=False)
        self.engine.wait = lambda seconds: setattr(self, "tip", test_land.RUNNING)
        self.tick()
        self.tip, self.tools.ci = test_land.GREEN, test_land.RED
        for _ in range(2):
            finish_merges(self.engine, self.cfg())
            self.tick()
        self.assertEqual((len(self.tools.notes), self.merged), (1, []))


for name in [name for name in dir(test_land.Lands) if name.startswith("test_")]:
    setattr(ReadyThenRed, name, None)  # its tests run in test_land.py


if __name__ == "__main__":
    unittest.main()
