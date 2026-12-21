import isolation  # noqa: F401
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_read_token import BUILD, READ  # noqa: E402
from workshop import session_token  # noqa: E402
from workshop.tools import Launch, Tools  # noqa: E402


class LiveCheckResume(unittest.TestCase):
    """A live check's agent starts with its own config and state. A herdr restart gives them back from what workshop wrote at the start."""

    def resumed(self, tools):
        outer = Path(tempfile.mkdtemp())
        own = {"WORKSHOP_CONFIG": "/s/c/config.toml", "XDG_STATE_HOME": "/s/c/state", "WORKSHOP_OUTER_CONFIG": "/real/config.toml", "WORKSHOP_OUTER_STATE_ROOT": str(outer)}
        with mock.patch("workshop.tools.state_root", return_value=outer), mock.patch("workshop.tools.run") as called, mock.patch("workshop.tools.permission_mode", return_value="auto"):
            tools.start_agent("a", "p1", Path("/runs/x"), flag=Path(tempfile.mkdtemp()) / "f.json", launch=Launch([], {"env": {"CLAUDE_CODE_SUBAGENT_MODEL": "haiku"} | own}))
        args = called.call_args.args
        self.assertIn("--session-id", args)
        target = Path(tempfile.mkdtemp()) / "env"
        session_token.session_token(outer, tools.agent_token, tools.read_token, json.dumps({"session_id": args[args.index("--session-id") + 1]}), {"CLAUDE_ENV_FILE": str(target)})
        back = target.read_text() if target.exists() else ""
        for key, value in own.items():
            self.assertIn(f"{key}={value}", back)

    def test_with_both_keys_a_resumed_check_agent_gets_its_own_config_and_state_back(self):
        self.resumed(Tools(BUILD, READ))

    def test_with_no_read_only_key_a_resumed_check_agent_gets_its_own_config_and_state_back(self):
        self.resumed(Tools(BUILD))


if __name__ == "__main__":
    unittest.main()
