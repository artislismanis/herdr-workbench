"""A retry of a step signed off under its old name: docs/reference/run-files.md, An old step in a saved run."""

import isolation  # noqa: F401
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_old_steps import NEW, OLD, old_code, saved_step
from test_work_item import Talk
from workshop.pipeline import expand
from workshop.shell import ToolError

REPORT = "### What\n\nA thing.\n\nPR: One\nPR: Two\n\nQUEUE: hold\nVERDICT: READY\n"


class MovedSignOff(Talk):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for step in OLD.values():
            (Path(folder.name) / step["prompt"]).write_text("Talk it over.\n", encoding="utf-8")
        patcher = mock.patch.dict(os.environ, {"WORKSHOP_PROMPTS": folder.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        super().setUp()

    def cut_off(self, old, **changes):
        """Leave a run signed off under the old name, with no part filed."""
        self.fresh()
        files, self.work_item.add_part = self.work_item.add_part, mock.Mock(side_effect=ToolError("GitHub is down"))
        with old_code():
            steps = [saved_step(old, **changes), *expand({"steps": ["queue"]}, "mine")["steps"]]
            run = self.agree(self.start({"name": "mine", "steps": steps}), REPORT)
        self.assertEqual((run.current["id"], len(self.signed()), self.filed()), (old, 1, 0))
        self.work_item.add_part = files

    def signed(self):
        return [said for said in self.work_item.reports if "Signed off" in str(said)]

    def filed(self):
        return [call[0] for call in self.calls].count("add_part")

    def test_a_sign_off_cut_off_before_the_update_isnt_commented_again(self):
        for old in OLD:
            for changes in ({}, {"output": "mine.md"}):
                with self.subTest(old, **changes):
                    self.cut_off(old, **changes)
                    run = self.engine.store.load("r", "prep-7")
                    self.assertEqual(run.current["id"], NEW[old])
                    run = self.engine.retry(run)
                    self.assertEqual((run.stands, len(self.signed()), self.filed()), ("finished", 1, 1))

    def test_a_report_changed_since_the_cut_off_is_commented_again(self):
        for old in OLD:
            with self.subTest(old):
                self.cut_off(old)
                run = self.engine.store.load("r", "prep-7")
                self.engine._report(run, run.current).write_text(REPORT.replace("A thing.", "Another thing."), encoding="utf-8")
                run = self.engine.retry(run)
                self.assertEqual((run.stands, len(self.signed())), ("finished", 2))


if __name__ == "__main__":
    unittest.main()
