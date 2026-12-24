"""A draft the tick leaves to the person stays theirs while another merge in its repo goes first: features/land.md."""

import isolation  # noqa: F401
import unittest

import test_land
from test_land import TOP, URL
from workshop.boardview import Standing
from workshop.engine_base import DROPPED, MERGING
from workshop.merging import saved_landing


class LeftBehindAMerge(test_land.Lands):
    def group(self):
        standing = Standing.of(self.engine.store, self.engine.reviewable, self.engine.clock(), landing=saved_landing(self.engine.store, self.cfg()))
        return [row.group for row in standing.rows if row.url == URL]

    def test_it_stays_under_needs_you(self):
        self.files = [".github/workflows/ci.yml"]
        self.tick()
        self.assertEqual((self.group(), self.engine.store.read(DROPPED)), (["Needs you"], {}))
        self.engine.store.write(MERGING, {TOP: {"run": "", "from": "b1", "approved": "b1"}})
        self.tick()
        self.assertEqual(self.group(), ["Needs you"])


for name in [name for name in dir(test_land.Lands) if name.startswith("test_")]:
    setattr(LeftBehindAMerge, name, None)  # its tests run in test_land.py


if __name__ == "__main__":
    unittest.main()
