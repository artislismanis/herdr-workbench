import isolation  # noqa: F401
import unittest

from test_engine_planning import Learning
from test_learn_escapes import Proposing


class WiderKey(unittest.TestCase):
    setUp, start, agent_writes, swept = Learning.setUp, Learning.start, Learning.agent_writes, Learning.swept
    guard = Proposing.guard

    def test_a_key_with_two_more_prs_of_its_own_gets_its_own_guard(self):
        files = {"21": ["a.py", "b.py"], "22": ["a.py", "b.py"], "23": ["b.py"], "24": ["b.py"]}
        self.tools.escapes = {f"c{key}": ("", changed) for key, changed in files.items()}
        for key in files:
            self.engine.store.note("r", key, "reverted", pr=f"https://x/pull/{key}", commit=f"c{key}")
        run = self.swept(self.guard("a.py"), self.guard("b.py"))
        self.assertEqual(run.reason, "1 of 2: Create a work item: Guard a.py?")


if __name__ == "__main__":
    unittest.main()
