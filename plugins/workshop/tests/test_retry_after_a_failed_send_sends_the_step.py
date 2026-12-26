"""A retry with a note, after a prompt that never arrived, gives the agent its step."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_lead_act_done
from workshop.shell import ToolError


class FailedSend(test_lead_act_done.Case):
    def test_the_agent_at_work_has_read_its_step(self):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        send = self.tools.prompt

        def fails(agent, text):
            if "prompt-ai-review" in text:
                raise ToolError("herdr agent prompt failed: timeout")
            send(agent, text)

        with mock.patch.object(self.tools, "prompt", side_effect=fails):
            run = self.finish_agent(run, run.step_agent, "build", "Done.\n")
        self.assertEqual((run.current["id"], run.stands), ("ai-review", "stop"), run.reason)
        self.tools.statuses[run.step_agent] = "idle"
        run = self.engine.retry(run, "Go again.", person=False, who="The Operator")
        read = [text for agent, text in self.tools.prompts if agent == run.step_agent and "prompt-ai-review" in text]
        self.assertTrue(read, f"agent {run.step_agent} is {run.stands} and never got its step")


if __name__ == "__main__":
    unittest.main()
