import isolation  # noqa: F401
import unittest

from test_engine_planning import Learning
from test_learn import log
from test_learn_escapes import Proposing

from workshop.pipeline import load
from workshop.shell import ToolError

DAY = 86400


class OutageGather(unittest.TestCase):
    setUp, start, agent_writes, swept = Learning.setUp, Learning.start, Learning.agent_writes, Learning.swept
    guard = Proposing.guard

    def test_a_recurrence_read_during_a_5xx_is_proposed_once_github_answers(self):
        self.tools.escapes = {f"f{key}": ("No tenant check.", ["a.py"]) for key in ("21", "22")}
        for key in ("21", "22"):
            log(self.engine.store, key, "followed_up", self.now - DAY, pr=f"https://x/pull/{key}", fix=f"f{key}")

        def down(repo, kind, by):
            raise ToolError("gh pr view failed: HTTP 502: 502 Bad Gateway (https://api.github.com/graphql)")

        self.tools.escape = down
        self.swept(self.guard("a.py"))
        del self.tools.escape
        run = self.engine.start("r", "sweep-learn-3", self.root, "main", load("sweep-learn"), self.source, sweeping="learn")
        run = self.agent_writes(run, [self.guard("a.py")])
        self.assertEqual(run.reason, "1 of 1: Create a work item: Guard a.py?")


if __name__ == "__main__":
    unittest.main()
