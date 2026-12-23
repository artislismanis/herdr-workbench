"""A secret stop is the person's, even where the file it names has the path of a hidden test."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_engine_proof_hidden import Hidden  # noqa: E402
from workshop import lead  # noqa: E402


class PersonStop(Hidden):
    def test_the_lead_agent_leaves_it_alone(self):
        run = self.to_implement()
        self.tools.secrets = ["tests/test_lock.py:2"]
        run = self.build(run)
        self.assertEqual((run.status, run.current["id"]), ("parked", "implement"), run.reason)
        self.assertNotIn("test_lock", "\n".join(self.source.reports))
        self.assertIn("tests/test_lock.py:2", run.reason)
        self.assertEqual(lead.stopped(run), "")


if __name__ == "__main__":
    unittest.main()
