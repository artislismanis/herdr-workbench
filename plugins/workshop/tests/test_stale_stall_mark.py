import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine import Engine  # noqa: E402,F401
from workshop.boardview import doing  # noqa: E402
from fakes import Case  # noqa: E402


class StaleStallMark(Case):
    def test_a_stop_and_retry_clear_the_stall_mark(self):
        self.engine.stall_minutes = 5
        self.engine.quiet_minutes = 999
        run = self.start()
        run.pipeline["steps"][0]["read_only"] = False
        for seconds in (1, 5 * 60 + 1):
            self.now += seconds
            run = self.engine.advance(run)
        self.assertTrue(run.stalled)
        self.engine._park(run, "stopped", "broken")
        self.engine.save(run)
        run = self.engine.retry(run, "again")
        self.now += 1
        run = self.engine.advance(run)
        self.assertEqual((run.stalled, doing(run)), (False, "working"))


if __name__ == "__main__":
    unittest.main()
