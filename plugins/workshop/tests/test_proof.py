import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.proof import bug_flag, criteria, regression, table_problems  # noqa: E402

HEAD = "| Criterion | Status | Evidence |\n|---|---|---|\n"


def report(rows):
    return f"Changed it.\n\n## Acceptance criteria\n\n{HEAD}{rows}\n\n## How to revert\n\nRevert the squash commit.\n"


class Criteria(unittest.TestCase):
    def test_reads_each_rows_criterion_status_and_evidence(self):
        rows = criteria(report("| Keeps lines | **pass** | `test_keeps` |\n| Says so | `unverified` | — |"))
        self.assertEqual([(r["criterion"], r["status"], r["evidence"]) for r in rows], [("Keeps lines", "pass", "`test_keeps`"), ("Says so", "unverified", "")])
        self.assertEqual(table_problems(rows), [])

    def test_a_pipe_in_the_evidence_stays_in_it(self):
        row = criteria(report("| Counts | pass | `ls \\| wc -l` printed 3 |"))[0]
        self.assertEqual(row["evidence"], "`ls \\| wc -l` printed 3")
        self.assertEqual(criteria(report("| Counts | pass | `ls | wc` |"))[0]["evidence"], "`ls|wc`")

    def test_a_missing_table_is_not_an_empty_one(self):
        self.assertIsNone(criteria("## Acceptance criteria\n\nAll done.\n"))
        self.assertIsNone(criteria("Nothing here."))
        self.assertEqual(criteria(report("")), [])
        self.assertIn("no table", table_problems(None)[0])
        self.assertIn("no rows", table_problems([])[0])

    def test_a_fail_an_unknown_status_and_a_bare_pass_are_problems(self):
        problems = table_problems(criteria(report("| A | fail | `x` |\n| B | done | `y` |\n| C | pass | |\n| D | pass | n/a |")))
        self.assertEqual(len(problems), 4)
        self.assertIn("A: the row says fail.", problems)
        self.assertIn("B: the status is done", problems[1])
        self.assertIn("C: a pass needs evidence.", problems)
        self.assertIn("D: a pass needs evidence.", problems)


class Regression(unittest.TestCase):
    def test_reads_the_test_and_its_files(self):
        text = "## Regression test\n\n- Test: `tests/test_cost.py::test_keeps`\n- Files: `./tests/test_cost.py`, tests/helpers.py\n"
        self.assertEqual(regression(text), ("tests/test_cost.py::test_keeps", ["tests/test_cost.py", "tests/helpers.py"]))

    def test_both_lines_are_needed(self):
        self.assertIsNone(regression("## Regression test\n\nTest: a::b\n"))
        self.assertIsNone(regression("Test: a\nFiles: b\n"))


class Bug(unittest.TestCase):
    def test_the_task_lists_line(self):
        for said in ("Bug: yes", "- Bug: yes", "**Bug:** yes"):
            self.assertTrue(bug_flag(f"# Tasks\n\n{said}\n"), said)
        for said in ("Bug: no", "Fixes the bug: yes, mostly", ""):
            self.assertFalse(bug_flag(said), said)


if __name__ == "__main__":
    unittest.main()
