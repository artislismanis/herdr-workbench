import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case  # noqa: E402
from workshop.pipeline import expand  # noqa: E402
from workshop.store import Run  # noqa: E402


class NewPlanAddsATakenFile(Case):
    def test_a_revised_plan_waits_for_a_run_that_is_already_building_the_file(self):
        pipeline = expand({"steps": ["tasks", "approve", "implement"]}, "gated")
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "FILES: src/b.py\nVERDICT: READY\n")
        self.assertEqual(run.status, "waiting")
        # A second run ends tasks later, shares nothing with the first plan and goes on to build.
        self.now += 100
        self.engine.store.save(Run("repo", "DE-0", "/x", "main", {"name": "ticket", "steps": []}, files_planned=["src/a.py"], files_at=self.now, begun=self.now))
        self.now += 100
        run = self.engine.reject(run, "Change src/a.py too.")
        run = self.finish_agent(run, run.step_agent or run.agent, "tasks", "FILES: src/a.py src/b.py\nVERDICT: READY\n")
        if run.status == "waiting":
            run = self.engine.approve(run)
        self.assertNotEqual((run.current["id"], run.phase), ("implement", "prompted"), "both runs build src/a.py")
        self.assertIn("Waits for DE-0", run.reason)


if __name__ == "__main__":
    unittest.main()
