import isolation  # noqa: F401
import unittest

from test_engine_proof_hidden import CODE, ENTRIES, STEPS, TASKS, Hidden
from workshop.pipeline import expand, validate


class PassedSet(Hidden):
    def test_a_rewrite_keeps_the_tests_that_proof_ran_after_a_pass_at_the_writer(self):
        pipeline = validate(expand({"steps": list(STEPS)}, "x"))
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source, commands={"test": 'pytest "$TEST"'})
        run = self.finish_agent(run, run.step_agent or run.agent, "tasks", TASKS)
        self.write_tests(ENTRIES)
        for _ in range(2):  # a report that quotes a test is sent back once, then stops the run
            run = self.finish_agent(run, run.step_agent, "acceptance-tests", f"{CODE}\nVERDICT: READY\n")
        self.assertEqual(run.status, "parked", run.reason)
        run = self.build(self.engine.accept(run))
        self.assertEqual(run.phase, "proof-hidden-0", run.reason)
        run.status, run.reason = "parked", "The proof stopped."
        self.engine.save(run)
        self.engine.retry(run, "The design changed.", to="acceptance-tests")
        self.assertTrue((self.kept() / "hidden-tests" / "earlier" / "1" / "manifest.json").exists())


if __name__ == "__main__":
    unittest.main()
