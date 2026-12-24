"""Once a plan stands, its `FILES:` line replaces the list of the design talk in the file hold."""
import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case  # noqa: E402
from workshop import workstreams  # noqa: E402
from workshop.engine_base import HELD_CHECK, files_of  # noqa: E402
from workshop.pipeline import expand  # noqa: E402


class DesignList(Case):
    def begin(self, key, *steps):
        return self.engine.start("repo", key, self.root, "main", expand({"steps": list(steps or ("tasks", "implement"))}, "ticket"), self.source)

    def ends(self, run, line):
        (self.engine.store.files(run) / "tasks.md").write_text(f"## Decision\n\nAsk: B?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n\n{line}\nVERDICT: READY\n", encoding="utf-8")
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        run = self.engine.advance(run)
        if run.current["id"] == "tasks":  # it was told of a plan written meanwhile, and has no clash
            self.tools.statuses[run.step_agent or run.agent] = "idle"
            run = self.engine.advance(run)
        return run

    def designed(self, *paths):
        workstreams.keep_one(self.engine.store, "repo", "DE-1", list(paths))

    def test_a_plan_that_leaves_out_a_file_of_the_design_holds_no_one_on_it(self):
        self.designed("src/engine_base.py", "src/a.py")
        first = self.ends(self.begin("DE-1"), "FILES: src/a.py")
        self.assertEqual(files_of(self.engine.store, first), ["src/a.py"])
        run = self.ends(self.begin("DE-2"), "FILES: src/engine_base.py")
        self.assertEqual((run.current["id"], run.phase, run.waits_on), ("implement", "prompted", ""))

    def test_a_plan_with_no_usable_line_leaves_the_design_list(self):
        self.designed("src/engine_base.py")
        for line in ("", "FILES: src/*.py"):
            with self.subTest(line=line):
                self.engine.store.path("repo", "DE-1").unlink(missing_ok=True)
                self.assertEqual(files_of(self.engine.store, self.ends(self.begin("DE-1"), line)), ["src/engine_base.py"])

    def test_the_design_list_stays_until_the_gate_on_the_plan_is_passed(self):
        self.designed("src/engine_base.py")
        run = self.ends(self.begin("DE-1", "tasks", "approve", "implement"), "FILES: src/a.py")
        self.assertEqual((run.status, files_of(self.engine.store, run)), ("waiting", ["src/engine_base.py"]))
        self.assertEqual(files_of(self.engine.store, self.engine.approve(run)), ["src/a.py"])

    def test_a_hold_on_a_run_with_no_plan_says_so_and_lets_go_once_the_plan_leaves_it_out(self):
        self.designed("src/engine_base.py")
        first = self.begin("DE-1")
        run = self.ends(self.begin("DE-2"), "FILES: src/engine_base.py")
        self.assertEqual(run.waits_on, "DE-1")
        self.assertIn("Waits for DE-1, which has no written plan yet.", run.reason)
        self.assertIn("`src/engine_base.py`", run.reason)
        self.assertNotIn("plans to change", run.reason)
        self.ends(first, "FILES: src/a.py")
        self.now += HELD_CHECK + 1
        run = self.engine.advance(self.engine.store.load("repo", "DE-2"))
        self.assertEqual((run.phase, run.waits_on, run.reason), ("prompted", "", ""))


if __name__ == "__main__":
    unittest.main()
