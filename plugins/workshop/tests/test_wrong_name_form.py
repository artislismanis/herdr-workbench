import isolation  # noqa: F401
import unittest

from workshop.engine_base import name_form


class JoinedTest(unittest.TestCase):
    def test_no_example_where_test_is_joined_or_given_to_k(self):
        for command in ('pytest -k"$TEST"', 'pytest -k="$TEST"', 'pytest tests/"$TEST"', 'pytest "tests/"$TEST', 'pytest "$TEST".py', 'pytest "$TEST"_test.py'):
            with self.subTest(command=command):
                self.assertNotIn("such as", name_form(command))
