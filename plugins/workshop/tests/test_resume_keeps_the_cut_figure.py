"""A pane read that gets no answer keeps the figure of the cut-off, so a higher reading starts nothing."""

import isolation  # noqa: F401
import unittest

import test_early_reset
from workshop import lead
from workshop.shell import Unanswered

ACT = ["resume"]


class TheCutFigure(test_early_reset.EarlyReset):
    def test_a_second_pane_read_with_no_answer_keeps_it(self):
        self.cut()
        run = self.at_reset(test_early_reset.MONDAY)
        self.transcript(weekly=test_early_reset.SECOND)
        self.tools.statuses[run.step_agent or run.agent] = "blocked"
        self.beat(95, ACT)
        run = self.beat(95, ACT, minutes=11)
        self.assertEqual(run.stands, "stop", run.reason)
        self.at_menu()
        run = self.beat(95, ACT)
        files = self.engine.store.files(run)
        self.assertEqual(lead.seen_of(files)["resume"]["cut"]["used"], 95)

        real, asked = self.tools.agent_status, []

        def second_read_fails(name):
            asked.append(name)
            if len(asked) == 2:
                raise Unanswered("herdr gave no answer")
            return real(name)

        self.tools.agent_status = second_read_fails
        lead.resume(self.engine, self.engine.store.find("DE-1"))
        self.tools.agent_status = real

        # Late in the week, where 97% is no faster than it can last, so no hold hides an early start.
        self.now = test_early_reset.SECOND - 6000
        self.assertEqual(self.beat(97, ACT, minutes=0).stands, "stop")


if __name__ == "__main__":
    unittest.main()
