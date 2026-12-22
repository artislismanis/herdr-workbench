import isolation  # noqa: F401
import subprocess
import unittest
from unittest import mock

import test_same_tests

NAME = "test_pytest_and_unittest_pick_the_same_tests"
BY_UNITTEST = "loaded test_a\ntest_a.A.test_one\n"
BY_PYTEST = """tests/test_a.py::A::test_one

=============================== warnings summary ===============================
tests/test_a.py:3
  /repo/plugins/workshop/tests/test_a.py:3: DeprecationWarning: an old call
    warnings.warn("an old call", DeprecationWarning)

1 test collected in 0.01s
"""


class SameTestsWarning(unittest.TestCase):
    def test_a_warning_or_a_print_is_not_counted_as_a_test(self):
        def listed(argv, **_):
            return subprocess.CompletedProcess(argv, 0, BY_PYTEST if "pytest" in argv else BY_UNITTEST, "")

        with mock.patch.object(test_same_tests.subprocess, "run", listed):
            getattr(test_same_tests.SameTests(NAME), NAME)()


if __name__ == "__main__":
    unittest.main()
