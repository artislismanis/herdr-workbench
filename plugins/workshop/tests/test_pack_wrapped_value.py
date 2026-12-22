import isolation  # noqa: F401
import unittest

from test_pack import Repo, section


class WrappedValue(Repo):
    def test_a_value_wrapped_in_parentheses_is_no_function(self):
        value = "const ready = (\n  first && %s\n);\n"
        self.base = self.commit({"src/a.ts": value % "second", "src/b.ts": "show(ready)\n"})
        text = self.built({"src/a.ts": value % "third"})
        self.assertEqual("", section(text, "Changed functions"))
        self.assertNotIn("src/b.ts:1", section(text, "Callers"))


if __name__ == "__main__":
    unittest.main()
