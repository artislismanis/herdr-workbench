"""A new session the usage limit owes a step saved under an old name: docs/reference/run-files.md, An old step in a saved run."""

import isolation  # noqa: F401
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_old_steps import NEW, OLD, old_code, saved_step
from test_work_item import Talk
from workshop.pipeline import expand

CUT_SAID = "The usage limit cut off the last session on this step."


class MovedLimitRestart(Talk):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for step in OLD.values():
            (Path(folder.name) / step["prompt"]).write_text("Talk it over.\n", encoding="utf-8")
        patcher = mock.patch.dict(os.environ, {"WORKSHOP_PROMPTS": folder.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        super().setUp()

    def owed(self, old):
        """Workshop as it was retries a stopped run left at the limit menu, and the usage limit holds the new session."""
        self.fresh()
        with old_code():
            run = self.start({"name": "mine", "steps": [saved_step(old), *expand({"steps": ["queue"]}, "mine")["steps"]]}, until=2)
            self.tools.hit_limit, self.tools.statuses[run.step_agent] = True, "blocked"
            self.engine._park(run, "Stopped for the test.", "broken")
            self.engine.save(run)
            self.engine.throttle.held = "The weekly limit holds steps."
            self.engine.retry(run)
            run = self.engine.store.load("r", "prep-7")
        self.assertEqual((run.current["id"], run.phase, run.limit_cut["replace"]), (old, "", old))
        self.tools.hit_limit, self.engine.throttle.held = False, ""

    def test_the_new_session_still_hears_why_after_the_update(self):
        for old in OLD:
            with self.subTest(old):
                self.owed(old)
                run = self.engine.advance(self.engine.store.load("r", "prep-7"))
                self.assertEqual((run.current["id"], run.phase), (NEW[old], "prompted"))
                sent = max(self.engine.store.files(run).glob(f"prompt-{NEW[old]}-*.md"))
                self.assertIn(CUT_SAID, sent.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
