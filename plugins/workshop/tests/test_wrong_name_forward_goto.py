import isolation  # noqa: F401

from test_engine_proof import TEST, Proving, built
from workshop.pipeline import load, validate

WRONG = "ERROR: nope (unittest.loader._FailedTest.nope)\nAttributeError: no attribute 'nope'\n\nRan 1 test in 0.000s\n\nFAILED (errors=1)"


class ForwardGoto(Proving):
    def test_a_reviewer_is_never_asked_for_the_name(self):
        self.commands = {"test": 'python3 -m unittest "$TEST"'}
        full = {step["id"]: step for step in load("ticket")["steps"]}
        steps = [full["tasks"], full["implement"], full["proof"] | {"then": {"FAILED": {"goto": "ai-review", "max": 1}}}, full["ai-review"]]
        run = self.engine.start("repo", "DE-1", self.root, "main", validate({"name": "x", "steps": steps}), self.source, commands=self.commands)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "Bug: yes\nVERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "implement", built(regression=TEST))
        run = self.ran(self.ran(run, "base", 1), "head", 1, WRONG)
        self.assertEqual(run.current["id"], "ai-review")
        self.assertNotIn("couldn't find or import the regression test", self.tools.prompts[-1][1])


del Proving
