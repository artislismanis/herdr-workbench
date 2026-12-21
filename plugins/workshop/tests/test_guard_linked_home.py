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


class LinkedHome(unittest.TestCase):
    def guard(self, cwd):
        real = Path(tempfile.mkdtemp())
        home = Path(tempfile.mkdtemp()) / "home"
        home.symlink_to(real)
        (real / ".herdr" / "worktrees" / "r" / "b").mkdir(parents=True)
        stdin = json.dumps({"session_id": "s2", "cwd": str(cwd(home, real) / ".herdr" / "worktrees" / "r" / "b"), "tool_name": "Bash", "tool_input": {"command": "workshop approve r/5"}})
        with mock.patch.dict(os.environ, {"HOME": str(home)}), mock.patch("sys.stdin", io.StringIO(stdin)):
            for name in (ROLE_VAR, GRANT_VAR, OUTER_STATE):
                os.environ.pop(name, None)
            return session_token.guard_main(Path(tempfile.mkdtemp()))

    def test_a_run_worktree_reached_through_a_linked_home_is_still_a_run_worktree(self):
        self.assertEqual(self.guard(lambda home, real: home), 2)

    def test_a_run_worktree_under_the_real_folder_of_a_linked_home_is_still_a_run_worktree(self):
        self.assertEqual(self.guard(lambda home, real: real), 2)
