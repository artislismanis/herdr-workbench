import isolation  # noqa: F401
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

import test_same_tests

NAME = "test_pytest_and_unittest_pick_the_same_tests"
MODULE = """import unittest

print(__name__)
print(__file__)


class A(unittest.TestCase):
    def test_one(self):
        pass
"""


class SameTestsPrints(unittest.TestCase):
    def test_a_one_word_print_on_import_is_not_counted_as_a_test(self):
        with tempfile.TemporaryDirectory() as home:
            tests = Path(home) / "tests"
            tests.mkdir()
            (tests / "test_a.py").write_text(MODULE)
            with mock.patch.object(test_same_tests, "TESTS", tests):
                counted = test_same_tests.SameTests(NAME).names("-c", test_same_tests.LISTED)
        self.assertEqual(counted, Counter({"A.test_one": 1}))


if __name__ == "__main__":
    unittest.main()
