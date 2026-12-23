"""Finding the delivering runs reads the run files a fixed number of times."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_land


class RunReads(test_land.Lands):
    def reads(self, extra):
        for number in range(extra):
            self.other(f"OLD-{number}", pr=f"https://github.com/o/r/pull/{100 + number}", landed="merged")
        with mock.patch.object(self.engine.store, "all", wraps=self.engine.store.all) as read, mock.patch("workshop.features.land.land", return_value=False):
            self.tick()
        return read.call_count

    def test_more_finished_runs_read_the_run_files_no_more_often(self):
        self.assertEqual(self.reads(0), self.reads(20))


for name in [name for name in dir(test_land.Lands) if name.startswith("test_")]:
    setattr(RunReads, name, None)  # its tests run in test_land.py


if __name__ == "__main__":
    unittest.main()
