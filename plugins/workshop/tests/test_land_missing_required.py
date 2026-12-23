"""A required check that has not started on the PR is a wait."""

import isolation  # noqa: F401
import unittest

import test_land
from workshop.engine_base import DROPPED
from workshop.merging import finish_merges


class MissingRequired(test_land.Lands):
    def test_it_is_told_to_nobody_and_merges_once_the_check_reports(self):
        both = test_land.GREEN + [{"name": "test", "state": "SUCCESS", "link": ""}]
        self.tools.required, self.tip = ("ci", "test"), both
        self.tick()
        self.assertEqual((self.tools.notes, self.engine.store.read(DROPPED)), ([], {}))
        self.tools.ci, self.now = both, self.now + 200
        finish_merges(self.engine, self.cfg())
        self.assertEqual(self.tick()[:1], [(test_land.URL, "a1")])


for name in [name for name in dir(test_land.Lands) if name.startswith("test_")]:
    setattr(MissingRequired, name, None)  # its tests run in test_land.py


if __name__ == "__main__":
    unittest.main()
