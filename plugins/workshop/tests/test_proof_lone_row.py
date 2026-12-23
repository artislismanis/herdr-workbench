import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.proof import criteria, table_problems  # noqa: E402


def report(last):
    return f"## Acceptance criteria\n\n| Criterion | Status | Evidence |\n|---|---|---|\n| A | pass | `x` |\n\n{last}\n|---|---|---|\n\n## How to revert\n\nRevert the squash commit.\n"


class LoneRow(unittest.TestCase):
    def test_a_fail_row_with_a_rule_below_still_fails(self):
        self.assertEqual(table_problems(criteria(report("| B | fail | `y` |"))), ["B: the row says fail."])

    def test_a_row_with_no_status_and_a_rule_below_still_fails(self):
        self.assertEqual(table_problems(criteria(report("| B | | `y` |"))), ["B: the status is empty, not pass, fail or unverified."])
