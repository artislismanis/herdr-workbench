import isolation  # noqa: F401
import unittest

from test_pack import Repo

NAMES = [f"step_{n:03}" for n in range(150)]


class CutList(Repo):
    def test_cut_callees_and_tests_are_listed_where_many_names_change(self):
        helpers = "".join(f"def help_{n:03}():\n    return 1\n\n\n" for n in range(150))
        steps = "".join(f"def {name}():\n    return help_{name[-3:]}()\n\n\n" for name in NAMES)
        users = "".join(f"def use_{name}():\n    return {name}()\n\n\n" for name in NAMES)
        tests = "".join(f"def test_{name}():\n    assert {name}()\n\n\n" for name in NAMES)
        self.base = self.commit({"app/steps.py": steps, "app/helpers.py": helpers, "app/users.py": users, "tests/test_steps.py": tests})
        text = self.built({"app/steps.py": steps.replace("()\n\n\n", "() + 1\n\n\n")}, cap=12_000)
        said = text.partition("\n## Cut by the cap\n")[2]
        self.assertIn("callees", said)
        self.assertIn("tests that name", said)


if __name__ == "__main__":
    unittest.main()
