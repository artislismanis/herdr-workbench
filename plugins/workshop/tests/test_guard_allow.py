"""A phrase in [agents] allow lifts the acting guard, as it lifts the deny rules."""

import isolation  # noqa: F401
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]


class Allow(unittest.TestCase):
    def test_an_allowed_command_runs_for_a_resumed_run_agent(self):
        folder = Path(tempfile.mkdtemp())
        (folder / "state" / "workshop" / "agent-settings" / "sessions").mkdir(parents=True)
        (folder / "state" / "workshop" / "agent-settings" / "sessions" / "builder-1.guard").write_text('{"role": "run", "grant": []}')
        (folder / "config.toml").write_text('[agents]\nallow = ["workshop retry"]\n')
        env = {k: v for k, v in os.environ.items() if k not in ("WORKSHOP_AGENT_KIND", "WORKSHOP_AGENT_ROLE", "WORKSHOP_AGENT_GRANT")} | {"XDG_STATE_HOME": str(folder / "state"), "WORKSHOP_CONFIG": str(folder / "config.toml"), "PYTHONPATH": str(PLUGIN)}

        def guard(command: str) -> int:
            stdin = json.dumps({"session_id": "builder-1", "tool_name": "Bash", "tool_input": {"command": command}})
            return subprocess.run(["python3", "-m", "workshop", "acting-guard"], input=stdin, env=env, cwd=PLUGIN, capture_output=True, text=True).returncode

        self.assertEqual(guard("workshop retry r/5"), 0)
        self.assertEqual(guard("workshop approve r/5"), 2)


if __name__ == "__main__":
    unittest.main()
