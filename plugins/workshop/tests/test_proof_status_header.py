import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.proof import criteria, table_problems  # noqa: E402


def report(second):
    return f"## Acceptance criteria\n\n| Criterion | Status | Evidence |\n|---|---|---|\n| A | pass | `x` |\n\n{second}\n\n## How to revert\n\nRevert the squash commit.\n"


class StatusHeader(unittest.TestCase):
    def test_a_second_table_with_a_status_word_in_its_header_counts(self):
        for table, problems in {
            "| Test | Base | Fail |\n|---|---|---|\n| `test_lock` | red | 0 |": ["Test: the status is base, not pass, fail or unverified.", "`test_lock`: the status is red, not pass, fail or unverified."],
            "| Run | Tests | Unverified |\n|---|---|---|\n| first | 12 | 0 |": ["Run: the status is tests, not pass, fail or unverified.", "first: the status is 12, not pass, fail or unverified."],
        }.items():
            with self.subTest(table):
                self.assertEqual(table_problems(criteria(report(table))), problems)


if __name__ == "__main__":
    unittest.main()
