"""A talk in a run's worktree keeps the acting commands after herdr resumes it."""

import isolation  # noqa: F401
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workshop import session_token  # noqa: E402
from workshop.tools import Tools  # noqa: E402


class TalkResume(unittest.TestCase):
    def test_a_resumed_talk_can_still_retry(self):
        root, files = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        tools = Tools("build-token", "read-token")
        with mock.patch("workshop.tools.run"):
            tools.talk("p1", files, "hello")
        env = json.loads((files / "talk-settings.json").read_text())["env"]
        session_token.session_token(root, "build-token", "read-token", json.dumps({"session_id": "talk-1"}), env)
        event = json.dumps({"session_id": "talk-1", "tool_name": "Bash", "tool_input": {"command": "workshop retry r/5"}})
        self.assertEqual(session_token.acting_guard(root, event, env), "")
        self.assertEqual(session_token.acting_guard(root, event, {}), "", "a talk that herdr resumed with a bare claude --resume")


if __name__ == "__main__":
    unittest.main()
