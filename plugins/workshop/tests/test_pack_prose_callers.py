import isolation  # noqa: F401
import unittest

from test_pack import CHANGE, Repo, section


class ProseCallers(Repo):
    def test_prose_that_names_a_function_leaves_its_caller_in(self):
        guide = "".join(f"The total on line {n} is rounded.\n" for n in range(2000))
        self.base = self.commit({"docs/guide.md": guide})
        text = self.built({"app/money.py": CHANGE["app/money.py"], "docs/guide.md": guide + "One more line.\n"})
        self.assertIn("### app/bill.py:4 bill", section(text, "Callers"))


if __name__ == "__main__":
    unittest.main()
