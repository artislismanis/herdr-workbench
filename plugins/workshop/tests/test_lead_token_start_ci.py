import isolation  # noqa: F401
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.tools import Tools  # noqa: E402

LEAD = "lead-token-for-tests"


class CiGetsNoLeadToken(unittest.TestCase):
    def test_a_ci_command_started_by_hand_gets_no_lead_token(self):
        with mock.patch.dict(os.environ, {"GH_TOKEN": LEAD, "GITHUB_TOKEN": LEAD}), mock.patch("workshop.tools.run") as called:
            Tools().start_ci("true", Path("/tmp"), "b")
        env = called.call_args.kwargs.get("env")
        self.assertIsNotNone(env, "start_ci passes no env, so it inherits the Principal token")
        self.assertEqual(sorted({"GH_TOKEN", "GITHUB_TOKEN"} & set(env)), [])
        self.assertEqual(env["BRANCH"], "b")


if __name__ == "__main__":
    unittest.main()
