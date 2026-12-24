import isolation  # noqa: F401
import unittest

from test_engine_planning import Learning
from test_learn_escapes import Proposing


class SiblingKey(unittest.TestCase):
    setUp, start, agent_writes, swept = Learning.setUp, Learning.start, Learning.agent_writes, Learning.swept
    reverts, guard = Proposing.reverts, Proposing.guard

    def again(self, answer):
        self.reverts("21", "22")
        answer(self.swept(self.guard("a.py")))
        old = self.tools.escapes
        self.reverts("23")  # only the new one: an old revert noted again counts as come back
        self.tools.escapes |= old
        self.engine.store.note("r", "sweep-learn-2", "swept")
        run = self.engine.start("r", "sweep-learn-3", self.root, "main", self.pipeline, self.source, sweeping="learn")
        return self.agent_writes(run, [self.guard("b.py")])

    @property
    def pipeline(self):
        from workshop.pipeline import load

        return load("sweep-learn")

    def test_an_approved_guard_isnt_asked_again_under_the_other_file(self):
        run = self.again(self.engine.approve)
        self.assertNotIn("Guard b.py", run.reason if run.status == "waiting" else "")

    def test_a_rejected_guard_isnt_asked_again_under_the_other_file(self):
        run = self.again(lambda run: self.engine.reject(run, "n"))
        self.assertNotIn("Guard b.py", run.reason if run.status == "waiting" else "")


if __name__ == "__main__":
    unittest.main()
