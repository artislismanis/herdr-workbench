import isolation  # noqa: F401
import unittest

from test_pack import Repo, section

NEXT = "\nexport function after() {\n  return %s\n}\n"
LAYOUTS = {
    "object in parentheses": "export const total = (n) => ({\n  size: n + %s,\n});\n",
    "body on the next line": "export const total = (n) =>\n  n + %s\n",
    "callback": "export const total = (n) => get(n).then((r) => {\n  return r + %s\n});\n",
}


class ArrowLayouts(Repo):
    def test_a_change_in_the_body_lists_the_arrow_and_stops_at_its_end(self):
        for layout, code in LAYOUTS.items():
            for tail in ("", NEXT % 2):
                with self.subTest(layout, followed=bool(tail)):
                    self.base = self.commit({"src/a.ts": code % 1 + tail})
                    changed = section(self.built({"src/a.ts": code % 100 + tail}), "Changed functions")
                    self.assertIn("### src/a.ts:1 total", changed)
                    self.assertNotIn("function after", changed)

    def test_a_change_after_the_arrow_does_not_list_it(self):
        for layout, code in LAYOUTS.items():
            with self.subTest(layout):
                self.base = self.commit({"src/a.ts": code % 1 + NEXT % 2})
                changed = section(self.built({"src/a.ts": code % 1 + NEXT % 3}), "Changed functions")
                self.assertNotIn(" total\n", changed)


if __name__ == "__main__":
    unittest.main()
