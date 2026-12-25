import isolation  # noqa: F401
import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_remind  # noqa: E402
from workshop import tick  # noqa: E402


class Clock(unittest.TestCase):
    def test_the_hour_of_the_run_changes_nothing(self):
        """A file of its own, so it can run against other helpers in `test_remind`."""
        for hour, minute in ((7, 27), (12, 0)):
            with self.subTest(hour=hour):
                clock = datetime(2026, 11, 9, hour, minute).timestamp()

                class Machine(datetime):
                    @classmethod
                    def now(cls, tz=None):
                        return datetime.fromtimestamp(clock, tz)

                with mock.patch("workshop.store.datetime", Machine), mock.patch.object(tick.time, "time", return_value=clock):
                    notices = test_remind.Notices()
                    notices.test_one_notice_after_half_an_hour()
                    notices.setUp()
                    self.assertEqual((notices.stop()[1], notices.done()[1]), (test_remind.MONDAY_NINE, test_remind.MONDAY_NINE))


if __name__ == "__main__":
    unittest.main()
