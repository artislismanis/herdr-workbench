"""A config that parses but holds an odd value under [agents] still leaves the acting guard refusing."""

import isolation  # noqa: F401
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]


def guard(session: str, command: str, config: str) -> int:
    folder = Path(tempfile.mkdtemp())
    (folder / "state" / "workshop" / "agent-settings" / "sessions").mkdir(parents=True)
    (folder / "state" / "workshop" / "agent-settings" / "sessions" / "builder-1.guard").write_text('{"role": "run", "grant": []}')
    (folder / "config.toml").write_text(config)
    env = {k: v for k, v in os.environ.items() if k not in ("WORKSHOP_AGENT_KIND", "WORKSHOP_AGENT_ROLE", "WORKSHOP_AGENT_GRANT")} | {"XDG_STATE_HOME": str(folder / "state"), "WORKSHOP_CONFIG": str(folder / "config.toml"), "PYTHONPATH": str(PLUGIN)}
    stdin = json.dumps({"session_id": session, "tool_name": "Bash", "tool_input": {"command": command}})
    return subprocess.run(["python3", "-m", "workshop", "acting-guard"], input=stdin, env=env, cwd=PLUGIN, capture_output=True, text=True).returncode


class OddConfig(unittest.TestCase):
    def test_an_agents_value_that_is_not_a_table_still_refuses_a_resumed_run_agent(self):
        for config in ("agents = 5\n", 'agents = ["workshop"]\n', 'agents = "workshop"\n'):
            for command in ("herdr pane run 1-2 x", "workshop approve r/5"):
                self.assertEqual(guard("builder-1", command, config), 2, f"{config} {command}")
                self.assertNotEqual(guard("yours", command, config), 2, f"{config} {command}")


if __name__ == "__main__":
    unittest.main()
