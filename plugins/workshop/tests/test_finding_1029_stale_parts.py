import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_base import built_parts  # noqa: E402
from workshop.pipeline import expand  # noqa: E402
from fakes import Case  # noqa: E402
from test_plan_check import repo  # noqa: E402

BEFORE = {"a.py": "def one():\n    return 1\n", "b.py": "x = 1\n"}
AFTER = {"a.py": "def one():\n    return 3\n", "b.py": "x = 1\n"}


class StaleParts(Case):
    """A restarted run that has not left implement counts by its own plan alone."""

    def begin(self, key, *steps, restart=False):
        return self.engine.start("repo", key, self.root, "main", expand({"steps": list(steps)}, "gated"), self.source, restart=restart)

    def planned(self, run, files):
        (self.engine.store.files(run) / "tasks.md").write_text(f"## Decision\n\nAsk: B?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n\nFILES: {files}\nVERDICT: READY\n", encoding="utf-8")
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        return self.engine.advance(run)

    def test_the_parts_of_a_dropped_run_hold_nothing_after_a_restart(self):
        self.engine.overlap_waits_for = lambda run: "merge"
        first = self.planned(self.begin("DE-1", "tasks", "implement", "qa"), "a.py")
        work = Path(self.root) / "old"
        repo(work, BEFORE, AFTER)
        first.worktree, first.ran = str(work), ["tasks", "implement"]
        self.engine.store.save(first)
        self.assertEqual(built_parts(self.engine.store, self.tools, first), ["a.py#one"])
        self.engine.drop(self.park_gone(first))
        self.planned(self.begin("DE-1", "tasks", "implement", "qa", restart=True), "b.py")
        other = self.planned(self.begin("DE-2", "tasks", "implement"), "a.py#one")
        self.assertEqual(other.waits_on, "")


if __name__ == "__main__":
    unittest.main()
