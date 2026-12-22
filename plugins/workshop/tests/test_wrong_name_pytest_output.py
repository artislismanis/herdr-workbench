import isolation  # noqa: F401
import unittest

from workshop.proof import name_not_found

HEAD = "===== test session starts =====\ncollected 0 items\n\n============ no tests ran in 0.01s ============\n"
COLLECT = "===== test session starts =====\ncollected 0 items / 1 error\n\nImportError while importing test module '/w/tests/test_b.py'.\nE   ModuleNotFoundError: No module named 'gone'\nERROR tests/test_b.py\n=============== 1 error in 0.02s ===============\n"


class UnbufferedPytest(unittest.TestCase):
    """pytest 9.2.0 as workshop runs it, with PYTHONUNBUFFERED: its error line comes after the summary."""

    def test_the_error_after_the_summary_is_a_wrong_name(self):
        for output in (
            f"{HEAD}ERROR: not found: /w/tests/test_a.py::nope\n(no match in any of [<Module test_a.py>])\n\n",
            f"{HEAD}ERROR: file or directory not found: test_a.T.test_a\n\n",
            f"{COLLECT}ERROR: found no collectors for /w/tests/test_b.py::test_b\n\n",
        ):
            with self.subTest(output=output):
                self.assertTrue(name_not_found(output))


UNFOUND = "E\nERROR: nope (unittest.loader._FailedTest.nope)\nAttributeError: no attribute 'nope'\n\nRan 1 test in 0.000s\n\nFAILED (errors=1)\n"
RAN = "F\nFAIL: test_a (test_a.T.test_a)\nAssertionError: 1 != 2\n\nRan 1 test in 0.000s\n\nFAILED (failures=1)\n"


class ListCommand(unittest.TestCase):
    """A `test` list ends with workshop's own `Failed:` lines, after the runner's summary."""

    def test_a_list_command_is_read_and_an_earlier_failure_still_counts(self):
        self.assertTrue(name_not_found(f'$ one "$TEST"\n{UNFOUND}Failed:\n  one "$TEST" (exit 1)\n'))
        self.assertFalse(name_not_found(f'$ one "$TEST"\n{RAN}$ two "$TEST"\n{UNFOUND}Failed:\n  one "$TEST" (exit 1)\n  two "$TEST" (exit 1)\n'))
