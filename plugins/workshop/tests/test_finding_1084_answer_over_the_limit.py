import isolation  # noqa: F401
import unittest

import test_engine_keeping
from workshop import shell


class AnswerOverTheLimit(test_engine_keeping.FixingCi):
    def test_an_answer_at_a_stopped_ci_step_waits_for_the_limit(self):
        run = self.agent_says(self.start(), "FIXED")
        run.status, run.phase = "parked", "pushed"
        self.engine.save(run)
        checks = self.tools.checks

        def refused(url):
            raise shell.Limited("gh pr failed: GraphQL: API rate limit already exceeded")

        self.tools.checks = refused
        run = self.engine.answer(run, "Go on.")
        self.assertEqual(run.status, "running", run.reason)
        self.tools.checks = checks
        run = self.later(run)
        self.assertNotEqual(run.status, "parked", run.reason)


for name in [name for name in dir(test_engine_keeping.FixingCi) if name.startswith("test_")]:
    setattr(AnswerOverTheLimit, name, None)  # its tests run in test_engine_keeping.py


if __name__ == "__main__":
    unittest.main()
