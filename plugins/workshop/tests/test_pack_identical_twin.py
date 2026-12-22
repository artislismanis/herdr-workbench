import isolation  # noqa: F401
import unittest

from test_pack import Repo, section

TWINS = "import sys\n\nif sys.platform == 'win32':\n    def f():\n        a()\n        b()\nelse:\n    def f():\n        a()\n"


class IdenticalTwin(Repo):
    def test_a_function_cut_to_match_its_twin_is_still_listed(self):
        self.base = self.commit({"app/t.py": TWINS, "use/t.py": "def use():\n    f()\n"})
        text = self.built({"app/t.py": TWINS.replace("        b()\n", "")})
        self.assertIn("### app/t.py:4 f", section(text, "Changed functions"))
        self.assertIn("### use/t.py:1 use", section(text, "Callers"))


if __name__ == "__main__":
    unittest.main()
