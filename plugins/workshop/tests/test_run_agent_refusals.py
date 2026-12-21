"""A run agent's launch flags refuse the workshop commands that act for the person."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_own_folders import refused  # noqa: E402
from workshop.tools import agent_settings  # noqa: E402


class RunAgent(unittest.TestCase):
    def test_a_run_agent_is_refused_the_acting_commands(self):
        deny = agent_settings(Path("/w"), base="main")["permissions"]["deny"]
        for command in ("workshop approve r/5", "uv run workshop merge r/5", "workshop start r 5"):
            self.assertTrue(refused(deny, "Bash", command), command)


if __name__ == "__main__":
    unittest.main()
