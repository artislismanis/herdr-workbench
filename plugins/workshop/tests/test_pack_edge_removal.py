import isolation  # noqa: F401
import unittest

from test_pack import Repo, section

MONEY = "def check(value):\n    return value\n\n\ndef total(items):\n    value = sum(items)\n    check(value)\n\n\n@check\ndef rate():\n    return 1\n"


class EdgeRemoval(Repo):
    def setUp(self):
        super().setUp()
        self.base = self.commit({"app/money.py": MONEY})

    def test_a_function_that_lost_its_last_line_is_listed(self):
        text = self.built({"app/money.py": MONEY.replace("    check(value)\n", "")})
        self.assertIn("### app/money.py:5 total", section(text, "Changed functions"))

    def test_a_function_that_lost_its_decorator_is_listed(self):
        text = self.built({"app/money.py": MONEY.replace("@check\n", "")})
        self.assertIn("rate\n\ndef rate", section(text, "Changed functions"))


if __name__ == "__main__":
    unittest.main()
