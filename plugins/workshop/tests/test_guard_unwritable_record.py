import isolation  # noqa: F401

import json
import os
import tempfile
import unittest
from pathlib import Path

from workshop import session_token


class Unwritable(unittest.TestCase):
    def test_a_session_with_no_record_is_refused_acting_commands_where_the_record_folder_cannot_be_written(self):
        root = Path(tempfile.mkdtemp())
        folder = root / "agent-settings" / "sessions"
        folder.mkdir(parents=True)
        call = lambda command: json.dumps({"session_id": "s2", "tool_name": "Bash", "tool_input": {"command": command}})
        folder.chmod(0o500)
        self.addCleanup(folder.chmod, 0o700)
        if os.access(folder, os.W_OK):
            self.skipTest("this user can write to any folder")
        self.assertTrue(session_token.acting_guard(root, call("workshop approve r/5"), {}))
        self.assertFalse(session_token.acting_guard(root, call("git status"), {}))

    def test_a_broken_config_still_writes_the_record(self):
        import io
        from unittest import mock

        from workshop import __main__ as entry

        root = Path(tempfile.mkdtemp())
        with mock.patch.object(entry, "state_root", return_value=root), mock.patch.object(entry, "config", side_effect=ValueError("bad")), mock.patch("sys.stdin", io.StringIO(json.dumps({"session_id": "s3"}))), mock.patch.dict(os.environ, {"WORKSHOP_AGENT_ROLE": "run"}):
            entry.main(["session-token"])
        self.assertTrue((root / "agent-settings" / "sessions" / "s3.guard").is_file())
