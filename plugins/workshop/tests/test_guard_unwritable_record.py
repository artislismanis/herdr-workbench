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
