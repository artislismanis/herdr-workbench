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


class SymlinkLoop(unittest.TestCase):
    def test_a_path_that_cannot_be_resolved_refuses_the_acting_commands(self):
        stdin = json.dumps({"session_id": "s3", "cwd": "/tmp", "tool_name": "Bash", "tool_input": {"command": "workshop approve r/5"}})
        loop = RuntimeError("Symlink loop from '/home/x/.herdr/worktrees'")
        with mock.patch.dict(os.environ, {}), mock.patch("sys.stdin", io.StringIO(stdin)), mock.patch.object(Path, "resolve", side_effect=loop):
            for name in (ROLE_VAR, GRANT_VAR, OUTER_STATE):
                os.environ.pop(name, None)
            try:
                code = session_token.guard_main(Path(tempfile.mkdtemp()))
            except RuntimeError as crash:
                self.fail(f"the guard crashed, so the hook exits 1 and the command runs: {crash}")
            self.assertEqual(code, 2)
