import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case  # noqa: E402
from workshop import boardview, workstreams  # noqa: E402
from workshop.engine_base import HELD_CHECK  # noqa: E402
from workshop.launch import overlap_held  # noqa: E402
from workshop.pipeline import expand  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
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

class PlanAtAGate(Case):
    def setUp(self):
        super().setUp()
        self.tools.ahead_count = 0  # a fresh branch

    def begin(self, key, *steps):
        return self.engine.start("repo", key, self.root, "main", expand({"steps": list(steps or ("tasks", "approve", "implement"))}, "gated"), self.source)

    def ends(self, run, step):
        (self.engine.store.files(run) / f"{step}.md").write_text(f"## Decision\n\nAsk: B?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n\nFILES: src/a.py\nVERDICT: READY\n", encoding="utf-8")
        agent = run.step_agent or run.agent
        self.tools.statuses[agent] = "idle"
        return self.engine.advance(run)

    def planned(self, key, *steps):
        return self.ends(self.begin(key, *steps), "tasks")

    def later(self, run):
        self.now += HELD_CHECK + 1
        return self.engine.advance(run)

    def at(self, run):
        return run.status, run.current["id"], run.waits_on

    def priority(self, key):
        self.source.labels = lambda asked: ["priority"] if asked == key else []

    def test_a_plan_at_a_gate_holds_no_started_run(self):
        self.planned("DE-1")
        self.assertEqual(self.at(self.planned("DE-2", "tasks", "implement")), ("running", "implement", ""))

    def test_a_priority_plan_at_a_gate_holds_no_building_run(self):
        self.priority("DE-1")
        self.planned("DE-1")
        self.assertEqual(self.at(self.planned("DE-2", "tasks", "implement")), ("running", "implement", ""))

    def test_a_plan_at_a_gate_holds_no_queued_ticket(self):
        self.planned("DE-1")
        for key in ("DE-1", "DE-2"):
            workstreams.keep_one(self.engine.store, "repo", key, ["src/a.py"])
        self.assertEqual(overlap_held(self.engine, {"repos": {"repo": {}}}, "repo", "DE-2", None), "")

    def test_a_waiting_run_goes_on_once_the_other_reaches_its_gate(self):
        workstreams.keep_one(self.engine.store, "repo", "DE-1", ["src/a.py"])
        first = self.begin("DE-1")
        second = self.planned("DE-2", "tasks", "implement")
        self.assertEqual(second.waits_on, "DE-1")
        self.assertEqual(self.ends(first, "tasks").current["id"], "tasks")  # told once of the plan of DE-2, written meanwhile
        self.ends(first, "tasks")
        self.assertEqual(self.at(self.later(second)), ("running", "implement", ""))

    def test_once_approved_it_waits_for_a_building_run(self):
        first = self.planned("DE-1")
        self.planned("DE-2", "tasks", "implement")
        self.assertEqual(self.at(self.engine.approve(first)), ("running", "implement", "DE-2"))

    def test_once_approved_a_run_with_a_design_talk_waits_too(self):
        workstreams.keep_one(self.engine.store, "repo", "DE-1", ["src/a.py"])
        first = self.planned("DE-1")
        self.planned("DE-2", "tasks", "implement")
        self.assertEqual(self.at(self.engine.approve(first)), ("running", "implement", "DE-2"))

    def test_of_two_plans_the_second_approved_waits(self):
        first, second = self.planned("DE-1"), self.planned("DE-2")
        self.assertEqual(self.at(self.engine.approve(second)), ("running", "implement", ""))
        self.assertEqual(self.at(self.engine.approve(first)), ("running", "implement", "DE-2"))

    def test_a_stopped_run_with_code_still_holds(self):
        self.park_gone(self.engine.approve(self.planned("DE-1")))
        self.assertEqual(self.planned("DE-2", "tasks", "implement").waits_on, "DE-1")

    def test_a_gate_with_commits_or_edits_or_no_answer_from_git_holds(self):
        def broken(work, base):
            raise ToolError("no origin/main")

        self.planned("DE-1")
        for name, value in (("ahead_count", 1), ("changed", ["?? a.py"]), ("ahead", broken)):
            with self.subTest(name), mock.patch.object(self.tools, name, value):
                run = self.planned("DE-2", "tasks", "implement")
                self.assertEqual(run.waits_on, "DE-1")
                self.engine.store.path("repo", "DE-2").unlink()

    def test_a_gate_after_the_build_still_holds(self):
        self.tools.ahead_count = 1
        self.tools.changed_parts = lambda work, base, ref="HEAD": ["src/a.py"]
        first = self.ends(self.planned("DE-1", "tasks", "implement", "approve"), "implement")
        self.assertEqual(self.at(first)[:2], ("waiting", "approve"))
        self.assertEqual(self.planned("DE-2", "tasks", "implement").waits_on, "DE-1")

    def test_explain_and_the_board_name_the_run_that_goes_first(self):
        self.planned("DE-1", "tasks", "implement")
        second = self.planned("DE-2", "tasks", "implement")
        self.assertIn("Held: Waits for DE-1", self.engine.explain(second))
        self.assertIn("Waits for DE-1", str(boardview.drill(second, [], "A title", "", "", 200)))


if __name__ == "__main__":
    unittest.main()
