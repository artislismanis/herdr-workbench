import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.proof import criteria, table_problems  # noqa: E402


def rows(second):
    return criteria(f"## Acceptance criteria\n\n| Criterion | Status | Evidence |\n|---|---|---|\n| A | pass | `x` |\n\n{second}\n\n## How to revert\n\nRevert the squash commit.\n")


class SecondTable(unittest.TestCase):
    def test_a_fail_row_in_a_table_with_a_criterion_or_status_column_still_fails(self):
        for table in (
            "| Criterion | Status | Proof |\n|---|---|---|\n| B | fail | `y` |",
            "| Criterion | Status | Evidence | Notes |\n|---|---|---|---|\n| B | fail | `y` | |",
            "| # | Criterion | Status | Evidence |\n|---|---|---|---|\n| 2 | B | fail | `y` |",
        ):
            with self.subTest(table):
                self.assertIn("B: the row says fail.", table_problems(rows(table)))

    def test_an_unverified_row_there_is_still_read(self):
        found = rows("| Criterion | Status | Proof |\n|---|---|---|\n| B | unverified | |")
        self.assertIn(("B", "unverified"), [(row["criterion"], row["status"]) for row in found])
