import isolation  # noqa: F401
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_independent_review as independent  # noqa: E402


class UnreadableCi(independent.Case):
    setUp = independent.Case.setUp
    draft, tick, sent = independent.Review.draft, independent.Review.tick, independent.Review.sent

    def test_a_garbled_answer_on_ci_gets_a_full_run(self):
        self.cfg = {"repos": {"repo": {"path": str(self.root)}}, "max_active": 5}
        self.replies, self.full = [], False
        with mock.patch.object(self.tools, "checks", side_effect=json.JSONDecodeError("Expecting value", "", 0)):
            self.assertIn(independent.FULL, self.sent([independent.PASSED]))


if __name__ == "__main__":
    unittest.main()
