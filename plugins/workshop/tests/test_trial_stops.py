import isolation  # noqa: F401
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fakes import FakeThrottle, FakeTools
from workshop.events import logged_as
from workshop.engine import Engine
from workshop.features import trial
from workshop.pipeline import load
from workshop.sources import Item, SweepSource
from workshop.store import Store


def ev(kind, **fields):
    return {"at": "2026-12-10T00:00:00Z", **logged_as(kind), "repo": "alpha", "key": "1", **fields}


def step(state, name, verdict=""):
    done = {"verdict": verdict} if state == "done" else {}
    return ev("step", step=name, state=state, arm="trial", model="sonnet", share=30, **done)


class Stops(unittest.TestCase):
    def test_a_sweeps_questions_at_its_gate_are_not_stops_of_the_sweep_step(self):
        root = Path(tempfile.mkdtemp())
        tools, work_item = FakeTools(root), mock.Mock()
        work_item.backlog.return_value = [Item("1", "Old", [], False)]
        source = SweepSource(work_item, "docs", [])
        engine = Engine(tools, Store(root / "state"), lambda run: source, FakeThrottle(), clock=lambda: 1000.0)
        pipeline = load("sweep-docs")
        next(s for s in pipeline["steps"] if s["id"] == "sweep")["trial"] = {"model": "opus", "share": 50}
        run = engine.start("r", "sweep-docs-1", root, "main", pipeline, source, sweeping="docs")
        files = engine.store.files(run)
        (files / "sweep.md").write_text("Looked around.\n\nVERDICT: DONE\n")
        (files / "proposals.json").write_text(json.dumps([{"action": "close", "key": "1", "why": "Done already"}]))
        tools.statuses[run.step_agent] = "idle"
        run = engine.advance(run)
        self.assertEqual((run.stands, run.current["id"]), ("wait", "decide"))
        self.assertEqual([row["stops"] for row in trial.rows(engine.store.history())], [0])

    def test_a_pass_by_hand_ends_the_step(self):
        log = [
            ev("claimed"), step("running", "tasks"), step("done", "tasks", "BLOCKED"),
            ev("stop", step="tasks", reason="The work item needs clarifying."),
            ev("overridden", step="tasks", note=""),
            ev("wait", reason="Are these the right tasks to build?"),
        ]
        self.assertEqual([row["stops"] for row in trial.rows(log)], [1])

    def test_a_question_that_mentions_approval_counts(self):
        log = [ev("claimed"), step("running", "ai-review"), ev("wait", step="ai-review", reason="Ask: Which change needs your approval?")]
        self.assertEqual([row["stops"] for row in trial.rows(log)], [1])
