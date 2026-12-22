import isolation  # noqa: F401
import unittest

from test_pack import Repo, section

GET = "export const $get = (u) => {\n  return u%s\n}\n"


class DollarName(Repo):
    def test_a_name_that_starts_with_a_dollar_has_callers(self):
        self.base = self.commit({"src/a.ts": GET % "", "src/b.ts": "const x = $get(1)\n"})
        text = self.built({"src/a.ts": GET % " + 1"})
        self.assertIn("- src/b.ts:1:", section(text, "Callers"))

    def test_a_name_that_starts_with_a_dollar_is_a_callee(self):
        top = "export const top = () => {\n  return %s\n}\n"
        self.base = self.commit({"src/a.ts": top % "1", "src/b.ts": "export const $get = () => 1\n"})
        text = self.built({"src/a.ts": top % "$get()"})
        self.assertIn("### src/b.ts:1 $get", section(text, "Callees"))


if __name__ == "__main__":
    unittest.main()
