import isolation  # noqa: F401
import unittest

from test_basewatch import CFG, ONE, TWO, Base, check
from workshop.engine_base import CI_MINUTES, CI_SETTLE
from workshop.merging import finish_merges
from workshop.shell import ToolError


class LateCheck(Base):
    def test_a_check_listed_after_the_others_passed_still_stops_the_base(self):
        self.merge(ONE)
        self.ci["merge1"] = check("SUCCESS")
        self.now += CI_SETTLE
        finish_merges(self.engine, CFG)
        self.ci["merge1"] = [*check("SUCCESS"), {"name": "test", "state": "FAILURE", "link": ""}]
        self.now += 60
        with self.assertRaisesRegex(ToolError, "as test failed"):
            self.merge(TWO)

    def test_a_check_still_running_after_an_hour_stops_the_base_when_it_fails(self):
        self.merge(ONE)
        self.ci["merge1"] = check("IN_PROGRESS")
        self.now += CI_MINUTES * 60
        finish_merges(self.engine, CFG)
        self.ci["merge1"] = check("FAILURE")
        with self.assertRaisesRegex(ToolError, "as ci failed"):
            self.merge(TWO)


if __name__ == "__main__":
    unittest.main()
