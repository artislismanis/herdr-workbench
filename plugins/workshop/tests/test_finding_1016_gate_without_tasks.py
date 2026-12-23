import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case  # noqa: E402
from workshop import workstreams  # noqa: E402
from workshop.launch import overlap_held  # noqa: E402
from workshop.pipeline import expand  # noqa: E402

OWN_PLAN = {"steps": ["spec", "approve", "implement"], "step": {"spec": {"read_only": True, "prompt": "tasks.md", "verdict": ["READY"]}, "approve": {"report": "spec"}}}


class GateWithoutTasks(Case):
    def test_a_run_that_never_checks_files_again_still_holds_at_its_gate(self):
        for key in ("DE-1", "DE-2"):
            workstreams.keep_one(self.engine.store, "repo", key, ["src/a.py"])
        run = self.engine.start("repo", "DE-1", self.root, "main", expand(OWN_PLAN, "gated"), self.source)
        (self.engine.store.files(run) / "spec.md").write_text("## Decision\n\nAsk: B?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n\nVERDICT: READY\n", encoding="utf-8")
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual((run.status, run.current["id"]), ("waiting", "approve"))
        self.assertIn("Waits for DE-1", overlap_held(self.engine, {"repos": {"repo": {}}}, "repo", "DE-2", None))


if __name__ == "__main__":
    unittest.main()
