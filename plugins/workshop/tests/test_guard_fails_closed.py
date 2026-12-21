"""The acting guard refuses when it can't tell, as only exit 2 stops the command."""

import isolation  # noqa: F401
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]


def guard(stdin: str, config: str) -> int:
    folder = Path(tempfile.mkdtemp())
    (folder / "state" / "workshop" / "agent-settings" / "sessions").mkdir(parents=True)
    (folder / "state" / "workshop" / "agent-settings" / "sessions" / "builder-1.guard").write_text('{"role": "run", "grant": []}')
    (folder / "config.toml").write_text(config)
    env = {k: v for k, v in os.environ.items() if k not in ("WORKSHOP_AGENT_KIND", "WORKSHOP_AGENT_ROLE", "WORKSHOP_AGENT_GRANT")} | {"XDG_STATE_HOME": str(folder / "state"), "WORKSHOP_CONFIG": str(folder / "config.toml"), "PYTHONPATH": str(PLUGIN)}
    return subprocess.run(["python3", "-m", "workshop", "acting-guard"], input=stdin, env=env, cwd=PLUGIN, capture_output=True, text=True).returncode


def event(tool_input, session="builder-1") -> str:
    return json.dumps({"session_id": session, "tool_name": "Bash", "tool_input": tool_input})


class FailsClosed(unittest.TestCase):
    def test_a_broken_config_still_refuses_a_resumed_run_agent(self):
        self.assertEqual(guard(event({"command": "herdr pane run 1-2 x"}), "not = = toml"), 2)

    def test_a_broken_config_leaves_a_session_with_no_record_alone(self):
        self.assertNotEqual(guard(event({"command": "workshop retry r/5"}, "yours"), "not = = toml"), 2)

    def test_an_event_it_cannot_read_is_refused(self):
        for stdin in ("not json", event("workshop approve r/5"), json.dumps(["x"])):
            self.assertEqual(guard(stdin, ""), 2, stdin)


if __name__ == "__main__":
    unittest.main()
