"""A diff swapped after the stop, with an `ask.md` beside it: the run is where the person and the agent are told it is."""

import isolation  # noqa: F401
import unittest

from test_protected_edit import SETTINGS, Edits, diff, edit


class ChangedAndAsked(Edits):
    def test_a_run_whose_agent_was_sent_back_to_work_is_not_left_waiting(self):
        old = self.ask().edit_digest
        (self.kept() / "protected-edit.md").write_text(edit(diff(SETTINGS, "{}", "[]"), SETTINGS))
        (self.kept() / "ask.md").write_text("Which?")
        before = len(self.tools.prompts)
        said = self.command(old)[1]
        run = self.now_run()
        self.assertEqual(self.text(), "{}\n")
        self.assertEqual(run.status == "running", len(self.tools.prompts) > before)
        if not run.edit_digest:
            self.assertNotIn("Read the new one", said)


if __name__ == "__main__":
    unittest.main()
