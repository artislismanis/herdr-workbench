import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals"))

import compare  # noqa: E402


class CheckingPass(unittest.TestCase):
    def test_the_checker_is_asked_about_the_work_item(self):
        reply = {"result": "VERDICT: PASS", "total_cost_usd": 0.5}
        with mock.patch.object(compare.score, "claude", return_value=reply) as claude:
            self.assertEqual(compare.check("The lock must hold.", "code", "first", "second"), ("VERDICT: PASS", 0.5))
        self.assertIn("The lock must hold.", claude.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
