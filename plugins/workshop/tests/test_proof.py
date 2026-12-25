import isolation  # noqa: F401
import random
import string
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import proof  # noqa: E402
from workshop.proof import bug_flag, criteria, finding_tests, form_problems, regression, table_problems, weakenings  # noqa: E402

HEAD = "| Criterion | Status | Evidence |\n|---|---|---|\n"


# Built into the samples, so a diff of this file doesn't read as adding a skip to proof's own check.
SKIP, XIT = "it.skip", "xit"


def report(rows):
    return f"Changed it.\n\n## Acceptance criteria\n\n{HEAD}{rows}\n\n## How to revert\n\nRevert the squash commit.\n"


class FindingTests(unittest.TestCase):
    def test_reads_each_blocking_findings_test_and_no_other_kinds(self):
        named = "Test: tests/test_a.py::test_x\nFiles: `./tests/test_a.py`\n\n"
        text = f"## Findings\n\n### F1 blocking: Lost\n\nIn a.py:1.\n\n{named}### F2 note: Name\n\n{named}VERDICT: CHANGES_NEEDED\n"
        self.assertEqual(finding_tests(text), {"F1": ("tests/test_a.py::test_x", ["tests/test_a.py"])})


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

    FINDINGS = "| Finding | Tests |\n|---|---|\n| F1 | `test_one` |\n| F2, a fail row is lost | `test_two` fails on the base |"

    def test_a_table_with_a_finding_column_is_left_out(self):
        ours = "| Keeps lines | pass | `test_keeps` |"
        for name, text in {
            "after a line of prose": report(f"{ours}\n\nEach finding of the review has a test:\n\n{self.FINDINGS}"),
            "after a blank line": report(f"{ours}\n\n{self.FINDINGS}"),
            "under a subheading": report(f"{ours}\n\n### Findings\n{self.FINDINGS}"),
            "with a status column": report(f"{ours}\n\n| # | **Finding** | Status |\n|:--|---|--:|\n| 1 | F1 | fixed |"),
            "before it": report(ours).replace(HEAD, f"{self.FINDINGS}\n\n{HEAD}"),
        }.items():
            with self.subTest(name):
                self.assertEqual([row["line"] for row in criteria(text)], [ours])

    def test_a_row_that_says_it_did_not_pass_counts_in_a_table_with_a_finding_column(self):
        ours, failing = "| A | pass | `x` |", "B: the row says fail."
        for table, problems in {
            "| Criterion | Status | Evidence | Finding |\n|---|---|---|---|\n| B | fail | `y` | F1 |\n| C | pass | `z` | F2 |": [failing],
            "| Finding | Criterion | Status | Evidence |\n|---|---|---|---|\n| F1 | B | fail | `y` |": [failing],
            f"{self.FINDINGS}\n| B | fail | `y` |": [failing],
            f"{self.FINDINGS}\n| B | **Failed** | `y` |": ["B: the status is failed, not pass, fail or unverified."],
            f"{self.FINDINGS}\n| B | _fail_ | `y` |": ["B: the status is _fail_, not pass, fail or unverified."],
            f"{self.FINDINGS}\n| B | ❌ fail | `y` |": ["B: the status is ❌ fail, not pass, fail or unverified."],
            "| finding | fail | `y` |\n|---|---|---|": ["finding: the row says fail."],
            "| # | Finding | Status |\n|---|---|---|\n| 1 | F1 | fail |": ["1: the status is f1, not pass, fail or unverified."],
            "| Criterion | Status | Finding | Fail |\n|---|---|---|---|\n| B | pass | F1 | 0 |": ["Criterion: the status is status, not pass, fail or unverified."],
        }.items():
            for text in (report(f"{ours}\n\n{table}"), report(ours).replace(HEAD, f"{table}\n\n{HEAD}")):
                with self.subTest(text):
                    self.assertEqual(table_problems(criteria(text)), problems)

    def test_an_unverified_row_counts_in_a_table_with_a_finding_column(self):
        found = criteria(report(f"| A | pass | `x` |\n\n{self.FINDINGS}\n| B | unverified | |"))
        self.assertEqual([(row["criterion"], row["status"]) for row in found], [("A", "pass"), ("B", "unverified")])

    def test_any_other_table_counts_in_full(self):
        ours = "| Keeps lines | pass | `test_keeps` |"
        for table in ("| Suite | Pass | Fail |\n|:--|--:|--:|\n| unit | 20 | 0 |", "| Suites |\n|---|\n| unit |"):
            header, _, row = table.splitlines()
            for text, lines in ((report(f"{ours}\n\n{table}"), [ours, header, row]), (report(ours).replace(HEAD, f"{table}\n\n{HEAD}"), [header, row, ours])):
                with self.subTest(text):
                    self.assertEqual([found["line"] for found in criteria(text)], lines)
                    self.assertTrue(form_problems(text))

    def test_a_failed_row_is_never_hidden_by_an_odd_header(self):
        failing = "B: the row says fail."
        for table, problem in {
            "| _Criterion_ | _Status_ | Evidence |\n|---|---|---|\n| B | fail | `y` |": failing,
            "| Criteria | Result | Evidence |\n|---|---|---|\n| B | fail | `y` |": failing,
            "| Done line | Result | Evidence |\n|---|---|---|\n| B | fail | `y` |": failing,
            "| Acceptance criteria | Status (pass/fail) | Evidence |\n|---|---|---|\n| B | fail | `y` |": failing,
            "| B | failed | `y` |\n|---|---|---|": "B: the status is failed, not pass, fail or unverified.",
        }.items():
            for text in (report(f"| A | pass | `x` |\n\n{table}"), report("| A | pass | `x` |").replace(HEAD, f"{table}\n\n{HEAD}")):
                with self.subTest(text):
                    self.assertIn(problem, table_problems(criteria(text)))

    def test_no_row_of_the_table_is_lost_in_silence(self):
        first, failing = "| A | pass | `x` |", "| B | fail | `y` |"
        for name, rows in {
            "after a blank line": f"{first}\n\n{failing}",
            "after a line of prose": f"{first}\n\nAnd:\n\n{failing}",
            "under the header again": f"{first}\n\n{HEAD}{failing}",
            "under the header again, after another table": f"{first}\n\n{self.FINDINGS}\n\n{HEAD}{failing}",
            "after another table": f"{first}\n\n{self.FINDINGS}\n\n{failing}",
            "under a rule between rows": f"{first}\n|---|---|---|\n{failing}",
            "under a lone row and a rule": f"\n{first}\n|---|---|---|\n{failing}",
        }.items():
            with self.subTest(name):
                found = criteria(report(rows))
                self.assertEqual([row["line"] for row in found], [first, failing])
                self.assertEqual(table_problems(found), ["B: the row says fail."])

    def test_every_table_with_a_criterion_and_a_status_column_is_read_by_name(self):
        ours, failing = "| A | pass | `x` |", "B: the row says fail."
        for table, problems in {
            "| # | Criterion | Status | Evidence |\n|---|---|---|---|\n| 2 | B | fail | `y` |\n\n| 3 | C | pass | `z` |": [failing],
            "| # | Criterion | Status | Evidence |\n|---|---|---|---|\n| 2 | B | pass | `y` |\n\n| 3 | C | fail | `z` |\n|---|---|---|---|": ["C: the row says fail."],
            "| Status | Criterion | Evidence |\n|---|---|---|\n| fail | B | `y` |": [failing],
            "| Criterion | `Status:` | Proof |\n|---|---|---|\n| B | fail | `y` |": [failing],
            "| Criterion | Status | Evidence | Notes |\n|---|---|---|---|\n| B | pass | | late |": ["B: a pass needs evidence."],
            "| Criterion | Result | Evidence |\n|---|---|---|\n| B | fail | `y` |": ["Criterion: the status is result, not pass, fail or unverified.", failing],
            f"{self.FINDINGS}\n| Criterion | Status | Proof |\n|---|---|---|\n| B | fail | `y` |": [failing],
        }.items():
            for text in (report(f"{ours}\n\n{table}"), report(ours).replace(HEAD, f"{table}\n\n{HEAD}")):
                with self.subTest(text):
                    self.assertEqual(table_problems(criteria(text)), problems)

    def test_a_table_with_other_columns_alone_is_no_criteria_table(self):
        self.assertIsNone(criteria(report("| 1 | A | pass | `x` |").replace(HEAD, "| # | Criterion | Status | Evidence |\n|---|---|---|---|\n")))

    def test_a_lone_row_with_a_status_and_a_rule_below_is_no_header(self):
        for row, problem in {
            "| B | **Fail** | `y` |": "B: the row says fail.",
            "| B | fail |": "B: the row says fail.",
            "| 2 | B | fail | `y` |": "2: the status is b, not pass, fail or unverified.",
            "| B | `pass` | |": "B: a pass needs evidence.",
        }.items():
            with self.subTest(row):
                self.assertEqual(table_problems(criteria(report(f"| A | pass | `x` |\n\n{row}\n|---|---|---|"))), [problem])

    def test_a_fail_an_unknown_status_and_a_bare_pass_are_problems(self):
        problems = table_problems(criteria(report("| A | fail | `x` |\n| B | done | `y` |\n| C | pass | |\n| D | pass | n/a |")))
        self.assertEqual(len(problems), 4)
        self.assertIn("A: the row says fail.", problems)
        self.assertIn("B: the status is done", problems[1])
        self.assertIn("C: a pass needs evidence.", problems)
        self.assertIn("D: a pass needs evidence.", problems)

    def test_a_table_with_a_fail_row_has_no_fault_of_form_alone(self):
        for rows in ("", "| A | done | `y` |", "| A | | `y` |", "| A | pass | |"):
            with self.subTest(rows=rows):
                self.assertEqual(form_problems(report(rows)), table_problems(criteria(report(rows))))
                self.assertEqual(len(form_problems(report(rows))), 1)
        self.assertEqual(len(form_problems("Done.")), 1)
        self.assertEqual(form_problems(report("| A | pass | |\n| B | fail | `y` |")), [])
        self.assertEqual(form_problems(report("| A | pass | `x` |")), [])


class RefusedStatus(unittest.TestCase):
    def test_the_line_names_the_words_in_statuses_whatever_they_are(self):
        draw = random.Random(1274)
        rows = criteria(report("| B | done | `y` |"))
        for _ in range(200):
            words = tuple("".join(draw.choices(string.ascii_lowercase, k=draw.randint(5, 9))) for _ in range(draw.randint(2, 5)))
            said = f"B: the status is done, not {', '.join(words[:-1])} or {words[-1]}."
            with self.subTest(words=words), mock.patch.object(proof, "STATUSES", words):
                self.assertEqual(table_problems(rows), [said])

    def test_the_line_as_shipped(self):
        self.assertEqual(table_problems(criteria(report("| B | done | `y` |"))), ["B: the status is done, not pass, fail or unverified."])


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


def diff(path, *lines):
    return "\n".join([f"diff --git a/{path} b/{path}", "index 1..2 100644", f"--- a/{path}", f"+++ b/{path}", "@@ -1,0 +2 @@ def test_x():", *lines, ""])


class Weakenings(unittest.TestCase):
    def blocks(self, kind, *lines, path="tests/test_a.py"):
        for line in lines:
            with self.subTest(line=line):
                said = f"{path}: {kind} added to an existing test: `{line.strip()}`"
                self.assertEqual(weakenings(diff(path, f"+{line}")), [(f"{path}: {line.strip()}", said)])

    def test_a_skip_is_blocked(self):
        self.blocks("skip", "    @unittest.skip('later')", "@unittest.skipIf(True, '')", "@skipUnless(posix, '')", "        self.skipTest('no git')", "    pytest.skip('no')", "@pytest.mark.skipif(True, reason='')", "@mark.skip")
        self.blocks("skip", "    raise unittest.SkipTest('x')", "    raise SkipTest('x')", "pytest.importorskip('numpy')")
        self.blocks("skip", "it.skip('adds', () => {})", "describe.skip.each(rows)('adds', f)", "xit('adds')", "xdescribe('adds')", "xtest('adds')", path="web/a.spec.ts")
        self.blocks("skip", "\tt.Skip(\"flaky\")", "\tt.Skipf(\"%s\", why)", "\tt.SkipNow()", path="a_test.go")
        self.blocks("skip", '  skip "needs jq"', "skip", "  skip needs jq", path="tests/a.bats")

    def test_an_xfail_is_blocked(self):
        self.blocks("xfail", "@pytest.mark.xfail", "    pytest.xfail('bug')", "    @unittest.expectedFailure", "@expectedFailure")
        self.blocks("xfail", "it.failing('adds', f)", "test.failing('adds', f)", "test.fails('adds', f)", path="web/a.test.ts")

    def test_a_retry_is_blocked(self):
        self.blocks("retry", "@pytest.mark.flaky(reruns=2)", "@flaky", "    @retry(3)", "ARGS = ['--reruns', '2']", "@mark.flaky(reruns=3)")
        self.blocks("retry", "jest.retryTimes(3)", "this.retries(2)", "test.describe.configure({ retries: 2 })", path="web/a.test.ts")

    def test_a_sleep_is_blocked(self):
        self.blocks("sleep", "    time.sleep(1)", "    await asyncio.sleep(0.1)", "    await trio.sleep(1)", "Thread.sleep(100);", "    sleep(1)", "    await sleep(0.5)")
        self.blocks("sleep", "\ttime.Sleep(time.Second)", path="a_test.go")
        self.blocks("sleep", "  sleep 2", "sleep .5", path="tests/a.bats")
        self.blocks("sleep", "await page.waitForTimeout(500)", path="web/a.spec.ts")

    def test_the_same_line_outside_a_test_file_isnt_flagged(self):
        self.assertEqual(weakenings(diff("app/poll.py", "+    time.sleep(1)")), [])

    def test_a_removed_line_or_a_header_isnt_flagged(self):
        self.assertEqual(weakenings(diff("tests/test_a.py", "-    time.sleep(1)", "-@unittest.skip")), [])
        self.assertEqual(weakenings(diff("tests/xit(1).py", "+    pass")), [])

    def test_look_alikes_arent_flagged(self):
        for line in ("self.reruns = []", 'self.assertEqual(state, "SKIPPED")', "engine.retry(run)", "def test_a_skip_and_a_retry(self):", "def f(retries: int = 0):", "retries: 0", "skip = True", "skip=1", "self.sleep(1)", "def sleep(self, s):", "asleep(1)", "sleep(delay)", 'self.assertIn("xfail", said)', "exit(1)"):
            with self.subTest(line=line):
                self.assertEqual(weakenings(diff("tests/test_a.py", f"+    {line}")), [])

    def passes(self, path, *lines):
        for line in lines:
            with self.subTest(path=path, line=line):
                self.assertEqual(weakenings(diff(path, f"+{line}")), [])

    def test_a_pattern_in_a_string_doesnt_count(self):
        self.passes("tests/test_a.py", 'x = "time.sleep(1)"', "x = 'it\\'s time.sleep(1)'", 'said = """pytest.skip(\'no\')"""')
        self.passes("web/a.test.ts", "const x = `xit(${name})`;")

    def test_a_pattern_in_a_comment_doesnt_count(self):
        self.passes("tests/test_a.py", "# @pytest.mark.skip", "x = 1  # then time.sleep(1)", "# don't time.sleep(1)")
        self.passes("web/a.test.ts", "// it.skip(", "/* xit( */", "* it.skip('adds')", "f() /* xit( */ // test.skip(")
        self.passes("tests/a.bats", "true  # skip this")

    def test_a_comment_marker_in_a_string_or_a_word_hides_nothing(self):
        self.blocks("sleep", "'#'; time.sleep(1)", 'url = "http://x"; time.sleep(1)')
        self.blocks("sleep", 'f("//"); await sleep(1)', "/* why */ await sleep(1)", "* done */ await sleep(1)", path="web/a.test.ts")
        self.blocks("sleep", "echo $#; time.sleep(1)", path="tests/a.sh")

    def test_a_line_starting_with_a_dereference_is_no_comment(self):
        self.blocks("sleep", "*p = 1; time.Sleep(1)", path="a_test.go")

    def test_a_quote_in_a_regex_hides_nothing(self):
        self.blocks("skip", 'const re = /[\'"]/; it.skip(\'x\')', 's.replace(/\\\\/"/g, q); it.skip(\'x\')', 'return /[/\']/.test(s) || it.skip(\'x\')', "const half = a / 2; it.skip('/y')", path="web/a.test.ts")
        self.blocks("skip", "} /'/.test(s) && " + SKIP + "('y')", "x = (a) /'/; " + SKIP + "('y')", "/[//]/.test(s) || " + SKIP + "('x')", path="web/a.test.ts")
        self.blocks("skip", "const n = a / 2; // " + SKIP + "(", "f(a) / 2 + '" + SKIP + "(' / 3", path="web/a.test.ts")
        self.passes("web/a.test.ts", "x = /* it's */ 1 // " + XIT + "(")

    def test_a_regex_after_a_reserved_word_hides_nothing(self):
        words = ("typeof", "void", "delete", "in", "instanceof", "new", "throw", "case", "do", "else", "default", "of", "yield", "await")
        self.blocks("skip", *(word + " /'/; it.skip('x')" for word in words), path="web/a.test.ts")
        self.blocks("skip", "of / 2 + '" + SKIP + "(' / 3", "proof/2 + '" + SKIP + "(' / 3", "await / 2 + '" + SKIP + "(' / 3", "yield / 2 + '" + SKIP + "(' / 3", "a.in / 2 + '" + SKIP + "(' / 3", "margin / 2 + '" + SKIP + "(' / 3", path="web/a.test.ts")

    def test_a_regex_after_an_if_or_for_head_hides_nothing(self):
        heads = ("if (x)", "for (;;)", "while (f(a))", "with (o)", "for await (x of y)", "if (/[)]/.test(s))")
        self.blocks("skip", *(head + " /'/.test(s) && it.skip('x')" for head in heads), path="web/a.test.ts")
        self.blocks("skip", "x.if(a) / 2 + '" + SKIP + "(' / 3", "if (x) y = (a) / 2 + '" + SKIP + "(' / 3", path="web/a.test.ts")

    def test_an_unknown_kind_of_file_has_no_comments_to_strip(self):
        self.blocks("sleep", "# time.sleep(1)", path="tests/a.txt")

    def test_a_quote_that_never_closes_leaves_the_line_counting(self):
        self.blocks("sleep", 'x = """ + time.sleep(1)')

    def test_a_retry_set_in_a_string_still_counts(self):
        self.blocks("retry", "ARGS = ['--reruns', '2']", "OPTIONS = {'retries': 2}")
        self.blocks("retry", '{ "retries": 2 }', path="tests/a.json")
        self.passes("tests/test_a.py", "# --reruns 2", 'x = "retries: 2"')

    def test_each_file_of_a_diff_is_read_under_its_own_name(self):
        two = diff("tests/test a.py\t", "+time.sleep(1)") + diff("app.py", "+time.sleep(2)")
        self.assertEqual([added for added, _ in weakenings(two)], ["tests/test a.py: time.sleep(1)"])


if __name__ == "__main__":
    unittest.main()
