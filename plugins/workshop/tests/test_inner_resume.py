import isolation  # noqa: F401
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import tokens  # noqa: E402
from test_read_token import BUILD, READ, SENT  # noqa: E402
from workshop import session_token  # noqa: E402
from workshop.gh_login import token_of  # noqa: E402
from workshop.tools import Tools  # noqa: E402


class InnerResume(unittest.TestCase):
    """The workshop inside a live check runs on the check state. A resume of one of its agents runs the hook on the outer state."""

    def test_a_builder_started_inside_a_check_gets_its_token_back_on_a_resume(self):
        outer, inner = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        check = {"WORKSHOP_CONFIG": "/s/c/config.toml", "XDG_STATE_HOME": str(inner), "WORKSHOP_OUTER_CONFIG": "/real/config.toml", "WORKSHOP_OUTER_STATE_ROOT": str(outer / "workshop")}
        with mock.patch.dict(os.environ, check), mock.patch("workshop.tools.run") as called, mock.patch("workshop.tools.permission_mode", return_value="auto"):
            Tools(BUILD, READ).start_agent("a", "p1", Path("/runs/x"), flag=Path(tempfile.mkdtemp()) / "f.json", read_only=False)
        args = called.call_args.args
        target = Path(tempfile.mkdtemp()) / "env"
        session_token.session_token(outer / "workshop", BUILD, READ, json.dumps({"session_id": args[args.index("--session-id") + 1]}), {"CLAUDE_ENV_FILE": str(target)})
        self.assertIn(SENT["GH_CONFIG_DIR"], target.read_text() if target.exists() else "")
        with mock.patch.dict(os.environ, check | {"WORKSHOP_CONFIG": tokens(BUILD, READ)}):
            self.assertEqual(token_of(args[args.index("--session-id") + 1]), BUILD)


if __name__ == "__main__":
    unittest.main()
