"""F7 of 1257: a send to the step of a run with a queued answer names a command."""

import isolation  # noqa: F401
import unittest

import test_stop_answer
import test_send_to
from test_retry_hooks_person import TERMINAL


class QueuedSend(test_stop_answer.PromptUp):
    def test_a_send_to_the_step_of_a_queued_answer_names_a_command(self):
        run = self.asking("tasks")
        self.tools.statuses[self.agent] = "idle"
        self.engine.full = lambda: True
        self.tools.unanswered = {self.agent}  # herdr doesn't answer, so the answer waits for a slot
        self.assertTrue(self.engine.answer(run, "Use v2").queued_at)
        self.tools.unanswered = set()
        self.tools.statuses[self.agent] = "blocked"
        code, _, err = self.run_main("send-to", "repo/DE-1", "tasks", **TERMINAL)
        self.assertEqual(code, 1, err)
        self.assertIn("`workshop ", err)


for name in {*dir(test_send_to.Sends), *dir(test_stop_answer.PromptUp)}:
    if name.startswith("test_"):
        setattr(QueuedSend, name, None)  # these run in their own files


if __name__ == "__main__":
    unittest.main()
