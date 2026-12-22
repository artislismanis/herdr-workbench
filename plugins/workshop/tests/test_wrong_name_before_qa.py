import isolation  # noqa: F401

from test_engine_proof import TEST, Proving, built
from workshop.pipeline import load, validate

WRONG = "ERROR: nope (unittest.loader._FailedTest.nope)\nAttributeError: no attribute 'nope'\n\nRan 1 test in 0.000s\n\nFAILED (errors=1)"


class ProofBeforeQa(Proving):
    def test_qa_still_runs_after_a_name_round(self):
        self.commands = {"test": 'python3 -m unittest "$TEST"', "qa": "make qa"}
        self.tools.tree = "built"
        full = {step["id"]: step for step in load("ticket")["steps"]}
        pipeline = validate({"name": "x", "steps": [full[name] for name in ("tasks", "implement", "proof", "qa", "ai-review")]})
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source, commands=self.commands)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "Bug: yes\nVERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "implement", built(regression=TEST))
        run = self.ran(self.ran(run, "base", 1), "head", 1, WRONG)
        run = self.finish_agent(run, run.step_agent, "implement", built(regression=TEST))
        run = self.ran(self.ran(run, "base", 1), "head", 0)
        self.assertEqual((run.current["id"], self.tools.commands.count("make qa")), ("qa", 1))


del Proving
