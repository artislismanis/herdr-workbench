import isolation  # noqa: F401
import unittest

from test_pack import Repo, section

STRAY = '"""a\rb\rc\rd"""\n'


class LoneCarriageReturn(Repo):
    def assert_listed(self, old: str, new: str) -> None:
        self.base = self.commit({"app/t.py": old})
        text = self.built({"app/t.py": new})
        self.assertIn(" g\n", section(text, "Changed functions"))

    def test_a_new_docstring_with_lone_returns_above_a_cut_function(self):
        self.assert_listed("def g():\n    one()\n    two()\n", f"{STRAY}def g():\n    one()\n")

    def test_new_code_with_lone_returns_above_a_cut_function(self):
        self.assert_listed("def g():\n    one()\n    two()\n", "x = 1\ry = 2\rz = 3\rdef g():\n    one()\n")


if __name__ == "__main__":
    unittest.main()
