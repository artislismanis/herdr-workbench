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

from workshop.doctor import preflight  # noqa: E402

LEAD = "lead-token-for-tests"


class PreflightGetsNoLeadToken(unittest.TestCase):
    def test_the_doctor_runs_a_preflight_with_no_lead_token(self):
        with tempfile.TemporaryDirectory() as path, mock.patch.dict(os.environ, {"GH_TOKEN": LEAD, "GITHUB_TOKEN": LEAD}):
            result = preflight("r", Path(path), 'test "${GH_TOKEN:-none}${GITHUB_TOKEN:-none}" = nonenone')
        self.assertTrue(result.ok, f"the preflight got the Principal token: {result.detail}")


if __name__ == "__main__":
    unittest.main()
