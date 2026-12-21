"""A run agent may still run the bare read forms of decisions, digest and reconcile, with a redirect."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_own_folders import refused  # noqa: E402
from workshop.tools import agent_settings  # noqa: E402


class ReadForms(unittest.TestCase):
    def test_a_bare_read_with_a_redirect_still_runs(self):
        deny = agent_settings(Path("/w"), base="main")["permissions"]["deny"]
        for command in ("workshop decisions 2>&1", "workshop digest > /tmp/d.txt", "workshop reconcile 2>/dev/null"):
            self.assertEqual(refused(deny, "Bash", command), [], command)


if __name__ == "__main__":
    unittest.main()
