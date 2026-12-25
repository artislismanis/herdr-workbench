import isolation  # noqa: F401
import unittest

import test_engine_keeping
from workshop import shell


class AnswerOverTheLimit(test_engine_keeping.FixingCi):
    def test_a_retry_where_someone_else_pushed_waits_for_the_limit(self):
        run = self.stopped()
        self.tools.tips[run.branch] = "theirs1"
        checks = self.tools.checks

        def refused(url):
            raise shell.Limited("gh pr failed: GraphQL: API rate limit already exceeded")

        self.tools.checks = refused
        run = self.engine.retry(run, "Go on.")
        self.assertEqual(run.status, "running", run.reason)
        self.tools.checks = checks
        run = self.later(run)
        self.assertNotEqual(run.status, "parked", run.reason)


for name in [name for name in dir(test_engine_keeping.FixingCi) if name.startswith("test_")]:
    setattr(AnswerOverTheLimit, name, None)  # its tests run in test_engine_keeping.py


if __name__ == "__main__":
    unittest.main()
