import isolation  # noqa: F401
import unittest

from test_basewatch import CFG, ONE, TWO, Base
from workshop.merging import finish_merges
from workshop.shell import ToolError


def checks(**states):
    return [{"name": name, "state": state, "link": ""} for name, state in states.items()]


class RepeatEvent(Base):
    def test_a_later_failure_is_noted_once_however_often_the_tip_read_fails(self):
        self.merge(ONE)
        self.ci["merge1"] = checks(lint="FAILURE", test="IN_PROGRESS")
        finish_merges(self.engine, CFG)
        self.ci["merge1"] = checks(lint="FAILURE", test="FAILURE")
        self.engine.tools.commit_sha.side_effect = ToolError("Bad gateway")
        for _ in range(2):
            with self.assertRaises(ToolError):
                self.merge(TWO)
        self.assertEqual([e["checks"] for e in self.engine.store.history() if e["type"] == "base_red"], [["lint"], ["lint", "test"]])


if __name__ == "__main__":
    unittest.main()
