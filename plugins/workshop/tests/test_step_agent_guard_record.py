import isolation  # noqa: F401
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_read_token import BUILD, repo  # noqa: E402
from test_doctor import flag_file  # noqa: E402
from workshop import session_token  # noqa: E402
from workshop.engine_base import LIVE_CHECK_STEP  # noqa: E402
from workshop.tools import Tools, launch_profile  # noqa: E402


class StepStart(unittest.TestCase):
    """A step agent started by start_agent gets a guard record of role run, with its grant."""

    def test_a_step_agent_start_records_role_run_and_its_grant(self):
        root, work = Path(tempfile.mkdtemp()), repo()
        launch = launch_profile(LIVE_CHECK_STEP, work, skills=False)
        calls = []

        real = subprocess.run

        def run(*args, **options):
            calls.append(args)
            return "" if args[0] == "herdr" else real(args, capture_output=True, text=True, check=True, **options).stdout

        with mock.patch("workshop.tools.run", side_effect=run), mock.patch("workshop.tools.permission_mode", return_value="auto"), mock.patch("workshop.tools.state_root", return_value=root), mock.patch.dict("os.environ", {}, clear=False) as env:
            env.pop("WORKSHOP_OUTER_STATE_ROOT", None)
            Tools(BUILD).start_agent("a", "p1", Path("/runs/x"), work=work, flag=flag_file(), launch=launch)
        start = next(args for args in calls if args[:3] == ("herdr", "agent", "start"))
        self.assertIn("--session-id", start, "a step agent with no read-only key gets no session id, so no record")
        session = start[start.index("--session-id") + 1]
        record = root / "agent-settings" / "sessions" / f"{session}.guard"
        self.assertTrue(record.exists(), "no guard record for a step agent")
        self.assertEqual(json.loads(record.read_text()), {"role": "run", "grant": ["start"]})
        event = json.dumps({"session_id": session, "tool_name": "Bash", "tool_input": {"command": "workshop start r 5"}, "cwd": str(Path.home() / ".herdr" / "worktrees" / "r" / "5")})
        self.assertEqual(session_token.acting_guard(root, event, {}), "", "a live-check agent is refused the start its step grants")


if __name__ == "__main__":
    unittest.main()
