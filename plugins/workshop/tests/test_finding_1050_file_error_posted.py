"""A file error quotes its path, so one over a hidden test stays off the ticket at any step."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_engine_proof_hidden import ENTRIES, STEPS, TASKS, Hidden  # noqa: E402
from workshop import hidden  # noqa: E402
from workshop.pipeline import expand, validate  # noqa: E402
from workshop.shell import ToolError  # noqa: E402


class FileError(Hidden):
    def assert_withheld(self, run):
        self.assertEqual(run.status, "parked")
        self.assertNotIn("test_lock", "\n".join([run.reason, *self.source.reports]))
        self.assertIn("Permission denied", self.file("hidden-tests/stop-reason.md"))

    def test_at_the_writer(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", validate(expand({"steps": STEPS}, "x")), self.source)
        run = self.finish_agent(run, run.step_agent or run.agent, "tasks", TASKS)
        self.write_tests(ENTRIES)
        path = str(self.kept() / "hidden-tests" / "tree" / "tests" / "test_lock.py")
        with mock.patch.object(hidden, "code_lines", side_effect=PermissionError(13, "Permission denied", path)):
            run = self.finish_agent(run, run.step_agent, "acceptance-tests", "VERDICT: READY\n")
        self.assert_withheld(run)

    def test_in_proof_before_the_copies_are_laid(self):
        run = self.to_implement()
        said = f"git hash-object failed: fatal: could not open '{self.copy()}' for reading: Permission denied"
        with mock.patch.object(self.tools, "committed", side_effect=ToolError(said)):
            run = self.build(run)
        self.assert_withheld(run)

    def test_putting_back_after_a_dead_tick(self):
        run = self.to_proof()
        run.phase, run.proof_laid = "", True
        self.engine.save(run)
        said = "git checkout-index failed: unable to create file tests/test_lock.py: Permission denied"
        with mock.patch.object(self.tools, "lay_tree", side_effect=ToolError(said)):
            run = self.engine.advance(run)
        self.assert_withheld(run)


if __name__ == "__main__":
    unittest.main()
