import isolation  # noqa: F401
import unittest
from pathlib import Path

from test_engine_proof_hidden import CODE, Hidden


class LeftCopy(Hidden):
    def test_no_other_agent_finds_the_tests_a_stopped_writer_tried(self):
        run = self.to_proof()
        run.status, run.reason = "parked", "The proof stopped."
        self.engine.save(run)
        self.tools.built = True
        run = self.engine.retry(run, "The design changed.", to="acceptance-tests")
        before = Path(self.tools.prompts[-1][1].split("try your tests, only in `")[1].split("`")[0])
        tried = before / "tests" / "test_lock.py"  # the writer tries its test where it's told to
        tried.parent.mkdir(parents=True, exist_ok=True)
        tried.write_text(f"def test_it():\n{CODE}\n", encoding="utf-8")
        for _ in range(3):  # asked for a verdict, then for usable tests, then the run stops
            run = self.finish_agent(run, run.step_agent, "acceptance-tests", "Half done.\n")
        self.assertEqual(run.status, "parked", run.reason)
        run = self.engine.retry(run, "The plan is wrong.", to="tasks")
        self.assertEqual((run.current["id"], run.status), ("tasks", "running"), run.reason)
        refused = tried.is_relative_to(self.kept() / "hidden-tests")
        self.assertTrue(refused or not tried.exists(), f"the next agent can read the writer's copy at {tried}")


if __name__ == "__main__":
    unittest.main()
