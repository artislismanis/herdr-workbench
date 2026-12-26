"""`resume` leaves a stop with an open question to the person, though its agent has gone and the limit is reset."""

import isolation  # noqa: F401
import unittest

import test_lead_act_done
from workshop.engine_base import RETRY_AFTER

ASK = "Ask: May I drop the table?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n"


class OpenQuestionWhenTheAgentWent(test_lead_act_done.Limited):
    def test_a_question_left_by_an_agent_that_went_stays_open_after_the_reset(self):
        for name in ("ask.md", "protected-edit.md"):
            with self.subTest(name=name):
                self.setUp()
                run = self.start()
                (self.kept() / name).write_text(ASK, encoding="utf-8")
                reset = self.now + 3 * 86400
                self.transcript(weekly=reset)
                self.tools.statuses[run.step_agent or run.agent] = "gone"
                run = self.engine.advance(run)
                self.assertEqual(run.stands, "stop", run.reason)
                self.tick(["resume"])
                self.now = reset + RETRY_AFTER
                self.usage()
                self.tick(["resume"])
                run = self.engine.store.find("DE-1")
                self.assertEqual((run.stands, (self.kept() / name).exists()), ("stop", True), "workshop answered the open question itself")


if __name__ == "__main__":
    unittest.main()
