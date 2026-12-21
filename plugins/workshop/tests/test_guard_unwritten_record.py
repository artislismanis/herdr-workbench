import isolation  # noqa: F401

import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workshop import session_token
from workshop.livecheck import OUTER_STATE
from workshop.tools import GRANT_VAR, ROLE_VAR


class Unwritten(unittest.TestCase):
    def call(self, stdin, role, run):
        with mock.patch.dict(os.environ), mock.patch("sys.stdin", io.StringIO(stdin)):
            for name in (ROLE_VAR, GRANT_VAR, OUTER_STATE):
                os.environ.pop(name, None)
            if role:
                os.environ[ROLE_VAR] = role
            return run()

    def test_a_resumed_run_agent_is_refused_where_its_record_failed_to_write_at_start(self):
        root = Path(tempfile.mkdtemp())
        sessions = root / "agent-settings" / "sessions"
        sessions.mkdir(parents=True)
        sessions.chmod(0o500)
        self.addCleanup(sessions.chmod, 0o700)
        if os.access(sessions, os.W_OK):
            self.skipTest("this user can write any folder")
        self.call(json.dumps({"session_id": "b1"}), "run", lambda: session_token.main(root, "", ""))
        sessions.chmod(0o700)
        bash = lambda command: json.dumps({"session_id": "b1", "tool_name": "Bash", "tool_input": {"command": command}})
        self.call(bash("git status"), "run", lambda: session_token.guard_main(root))
        self.assertEqual(self.call(bash("workshop approve r/5"), "", lambda: session_token.guard_main(root)), 2, "the record failed to write at the start, and the folder was unsealed later")

    def test_a_run_agent_is_refused_a_bash_call_where_its_record_cannot_be_written(self):
        root = Path(tempfile.mkdtemp())
        sessions = root / "agent-settings" / "sessions"
        sessions.mkdir(parents=True)
        sessions.chmod(0o500)
        self.addCleanup(sessions.chmod, 0o700)
        if os.access(sessions, os.W_OK):
            self.skipTest("this user can write any folder")
        call = json.dumps({"session_id": "b1", "tool_name": "Bash", "tool_input": {"command": "git status"}})
        self.assertEqual(self.call(call, "run", lambda: session_token.guard_main(root)), 2)
        self.assertFalse((sessions / "b1.guard").exists())
