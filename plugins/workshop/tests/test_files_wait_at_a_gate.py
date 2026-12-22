import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case  # noqa: E402
from workshop.pipeline import expand  # noqa: E402
from workshop.store import Run  # noqa: E402


class PassAtAGate(Case):
    def test_a_pass_gets_a_gated_run_off_its_shared_files_wait(self):
        self.engine.store.save(Run("repo", "DE-0", "/x", "main", {"name": "ticket", "steps": []}, files_planned=["src/a.py"], files_at=500.0, begun=500.0))
        pipeline = expand({"steps": ["tasks", "approve", "implement"]}, "gated")
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "FILES: src/a.py\nVERDICT: READY\n")
        if run.status == "running":  # held before the gate, where the docs say a pass ends the wait
            self.now += 61
            run = self.engine.accept(run)
        self.assertEqual((run.status, run.current["id"]), ("waiting", "approve"))


if __name__ == "__main__":
    unittest.main()
