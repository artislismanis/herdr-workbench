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


def as_on_python_3_14(test):
    """Python 3.14 reads any error in `is_file`, `is_dir` and `exists` as no such path. `bin/workshop` runs `/usr/bin/python3`, which can be 3.14."""
    test = mock.patch.object(Path, "is_file", lambda self, **_: os.path.isfile(self))(test)
    test = mock.patch.object(Path, "is_dir", lambda self, **_: os.path.isdir(self))(test)
    return mock.patch.object(Path, "exists", lambda self, **_: os.path.exists(self))(test)


class Unreachable(unittest.TestCase):
    def guard(self, root, session):
        call = json.dumps({"session_id": session, "tool_name": "Bash", "tool_input": {"command": "workshop approve r/5"}})
        with mock.patch.dict(os.environ), mock.patch("sys.stdin", io.StringIO(call)):
            for name in (ROLE_VAR, GRANT_VAR, OUTER_STATE):
                os.environ.pop(name, None)
            return session_token.guard_main(root)

    @as_on_python_3_14
    def test_a_resumed_run_agent_is_refused_where_its_record_cannot_be_reached(self):
        root = Path(tempfile.mkdtemp())
        session_token.session_token(root, "", "", json.dumps({"session_id": "s1"}), {ROLE_VAR: "run"})
        folder = root / "agent-settings"
        self.assertEqual(self.guard(root, "s1"), 2)
        folder.chmod(0o600)
        self.addCleanup(folder.chmod, 0o700)
        if os.access(folder / "sessions", os.F_OK):
            self.skipTest("this user can open any folder")
        self.assertEqual(self.guard(root, "s1"), 2, "the run agent hid its own record")
        self.assertEqual(self.guard(root, "s2"), 2, "a session whose record could not be written")
