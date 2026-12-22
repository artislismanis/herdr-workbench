import isolation  # noqa: F401
import unittest
from unittest import mock

from test_pack import Repo, pack, section

NEXT = "\nexport function after() {\n  return 2\n}\n"
ARROWS = {
    "chain": "export const total = (items) => items\n  .map((i) => i + %s)\n  .filter(Boolean)\n",
    "wrapped object parameter": "export const total = ({\n  a,\n}) =>\n  a + %s\n",
    "text at the margin": "export const total = (n) => {\n  const s = `\nmargin\n`\n  return s + %s\n}\n",
    "brace on its own line": "export const total = (n) =>\n{\n  return n + %s\n}\n",
}
VALUES = {
    "jsx": "const view = (\n  <ul>{items.map((i) => <li>{i + %s}</li>)}</ul>\n)\n",
    "condition": "const ready = (first &&\n  second + %s)\n",
}


class ScriptEdges(Repo):
    def test_more_arrow_layouts_list_the_arrow_alone(self):
        for layout, code in ARROWS.items():
            with self.subTest(layout):
                self.base = self.commit({"src/a.ts": code % 1 + NEXT})
                changed = section(self.built({"src/a.ts": code % 100 + NEXT}), "Changed functions")
                self.assertIn("### src/a.ts:1 total", changed)
                self.assertIn(code % 100, changed)
                self.assertNotIn("function after", changed)

    def test_a_wrapped_value_that_holds_an_arrow_is_no_function(self):
        for kind, code in VALUES.items():
            with self.subTest(kind):
                self.base = self.commit({"src/a.ts": code % 1})
                self.assertEqual("", section(self.built({"src/a.ts": code % 2}), "Changed functions"))

    def test_a_dollar_at_the_end_or_inside_a_name_has_callers_and_callees(self):
        for name in ("get$", "a$b"):
            with self.subTest(name):
                top = "export const top = () => {\n  return %s\n}\n"
                files = {"src/a.ts": top % "1", "src/b.ts": f"export const {name} = () => 1\n", "src/c.ts": "const x = top()\n"}
                self.base = self.commit(files)
                self.assertIn(f"### src/b.ts:1 {name}", section(self.built({"src/a.ts": top % f"{name}()"}), "Callees"))
                self.base = self.commit({**files, "src/c.ts": f"const x = {name}()\n"})
                self.assertIn("- src/c.ts:1:", section(self.built({"src/b.ts": f"export const {name} = () => 2\n"}), "Callers"))

    def test_the_slowest_lines_still_read_leave_one_fast(self):
        self.assertEqual("", pack.defined("const a: " + "=<>(x):" * 20_000))

    def test_the_time_limit_stops_the_line_loop(self):
        code = "const a = () => 1\nconst b = () => %s\nconst c = () => 3\n"
        self.base = self.commit({"src/a.ts": code % 2})
        clock = [0.0]

        def late(line):
            clock[0] += pack.SECONDS + 1
            return ""

        with mock.patch.object(pack.time, "monotonic", lambda: clock[0]), mock.patch.object(pack, "defined", side_effect=late) as read:
            with self.assertRaises(pack.ToolError):
                self.built({"src/a.ts": code % 4})
        self.assertEqual(1, read.call_count)


if __name__ == "__main__":
    unittest.main()
