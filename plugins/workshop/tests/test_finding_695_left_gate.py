"""A run sent back from a rule gate by another command leaves no gate behind: features/diff_rules.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fakes import Case  # noqa: E402
from test_diff_rules import BASE, SQL, rule  # noqa: E402
from test_note import NEW, Noted  # noqa: E402


def gates(run):
    return [step["id"] for step in run.pipeline["steps"] if step.get("rules")]


class Rethought(Case):
    def test_a_rethink_takes_the_gate_out(self):
        self.tools.files_at[BASE] = rule()
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.tools.touched_files = [SQL]
        run = self.finish_agent(run, run.step_agent or run.agent, "implement")
        self.assertEqual((run.status, gates(run)), ("waiting", ["implement-rules"]))
        run = self.engine.rethink(run, "Plan it again")
        self.assertEqual((run.current["id"], gates(run)), ("tasks", []))
        self.tools.touched_files = []
        run = self.finish_agent(run, run.step_agent or run.agent, "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent or run.agent, "implement")
        self.assertEqual((run.status, run.current["id"]), ("running", "ai-review"), run.reason)


class Renoted(Noted):
    def test_a_note_that_changes_a_done_line_takes_the_gate_out(self):
        self.tools.files_at[BASE] = rule()
        run = self.to_implement()
        self.tools.touched_files = [SQL]
        run = self.build(run)
        self.assertEqual((run.status, gates(run)), ("waiting", ["implement-rules"]), run.reason)
        run = self.leave("--done-line", "1", NEW)
        self.assertEqual((run.current["id"], gates(run)), ("acceptance-tests", []))


if __name__ == "__main__":
    unittest.main()
