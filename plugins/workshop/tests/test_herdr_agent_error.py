import isolation  # noqa: F401
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import tools  # noqa: E402
from workshop.shell import Unanswered  # noqa: E402
from workshop.tools import Tools  # noqa: E402

LIVE = subprocess.CompletedProcess([], 0, json.dumps({"result": {"agent": {"agent_status": "working"}}}), "")


def refused(code):
    return subprocess.CompletedProcess([], 1, "", json.dumps({"error": {"code": code, "message": "about this one"}, "id": "cli"}))


class AgentError(unittest.TestCase):
    """herdr answered, with an error about one agent or pane, so the others are still asked."""

    def test_an_error_about_one_agent_does_not_stop_the_others_being_asked(self):
        tool = Tools()
        with mock.patch.object(tools, "herdr_run", side_effect=[refused("agent_target_ambiguous")] * tools.LOOKUP_TRIES + [LIVE]) as herdr, mock.patch.object(tools.time, "sleep"):
            with self.assertRaises(Unanswered):
                tool.agent_status("bad")
            try:
                tool.agent_status("good")
            except Unanswered:
                pass
        self.assertEqual(herdr.call_count, tools.LOOKUP_TRIES + 1, "the other agent was never asked")


if __name__ == "__main__":
    unittest.main()
