import isolation  # noqa: F401
import unittest

from test_engine_planning import Learning
from test_learn_escapes import Proposing


class OneFix(unittest.TestCase):
    setUp, start, agent_writes, swept = Learning.setUp, Learning.start, Learning.agent_writes, Learning.swept
    guard = Proposing.guard

    def test_one_fix_that_follows_two_prs_proposes_nothing(self):
        fix = "https://x/pull/90"
        self.tools.escapes = {fix: ("Fix the tenant check", ["a.py"])}
        for key in ("21", "22"):
            self.engine.store.note("r", key, "followed_up", pr=f"https://x/pull/{key}", fix=fix)
        run = self.swept(self.guard("a.py"))
        self.assertEqual((run.stands, run.landed), ("finished", "swept"))


if __name__ == "__main__":
    unittest.main()
