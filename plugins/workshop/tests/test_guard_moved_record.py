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


class Moved(unittest.TestCase):
    def guard(self, cwd, command="workshop approve r/5"):
        home = Path(tempfile.mkdtemp())
        root = Path(tempfile.mkdtemp())
        stdin = json.dumps({"session_id": "s2", "cwd": str(cwd(home)), "tool_name": "Bash", "tool_input": {"command": command}})
        with mock.patch.dict(os.environ, {"HOME": str(home)}), mock.patch("sys.stdin", io.StringIO(stdin)):
            for name in (ROLE_VAR, GRANT_VAR, OUTER_STATE):
                os.environ.pop(name, None)
            return session_token.guard_main(root)

    def test_a_session_with_no_record_in_a_run_worktree_is_refused_the_acting_commands(self):
        self.assertEqual(self.guard(lambda home: home / ".herdr" / "worktrees" / "r" / "b"), 2)

    def test_what_reads_still_runs_there(self):
        self.assertEqual(self.guard(lambda home: home / ".herdr" / "worktrees" / "r" / "b", "git status"), 0)

    def test_your_own_session_elsewhere_passes(self):
        self.assertEqual(self.guard(lambda home: home / "code"), 0)
