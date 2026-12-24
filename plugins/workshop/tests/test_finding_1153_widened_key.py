import isolation  # noqa: F401
import unittest

from test_engine_planning import Learning
from test_learn_escapes import Proposing

from workshop.pipeline import load


class WidenedKey(unittest.TestCase):
    setUp, start, agent_writes, swept = Learning.setUp, Learning.start, Learning.agent_writes, Learning.swept
    reverts, guard = Proposing.reverts, Proposing.guard

    def again(self, answer):
        self.reverts("21", "22")
        answer(self.swept(self.guard("a.py")))
        self.tools.escapes |= {"c23": ("", ["a.py"]), "c24": ("", ["a.py"]), "c25": ("", ["c.py"])}
        for key, commit in (("23", "c23"), ("24", "c24"), ("21", "c25")):
            self.engine.store.note("r", key, "reverted", pr=f"https://x/pull/{key}", commit=commit)
        self.engine.store.note("r", "sweep-learn-2", "swept")
        run = self.engine.start("r", "sweep-learn-3", self.root, "main", load("sweep-learn"), self.source, sweeping="learn")
        return self.agent_writes(run, [self.guard("b.py")])

    def test_an_approved_guard_stays_answered_once_its_key_has_two_more_prs(self):
        run = self.again(self.engine.approve)
        self.assertNotIn("Guard b.py", run.reason if run.status == "waiting" else "")

    def test_a_rejected_guard_stays_answered_once_its_key_has_two_more_prs(self):
        run = self.again(lambda run: self.engine.reject(run, "n"))
        self.assertNotIn("Guard b.py", run.reason if run.status == "waiting" else "")


if __name__ == "__main__":
    unittest.main()
