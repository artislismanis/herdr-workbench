import isolation  # noqa: F401
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_base import shared  # noqa: E402
from workshop.features import plan_check  # noqa: E402
from test_plan_check import repo  # noqa: E402


class WrongNames(unittest.TestCase):
    def changed(self, path, before, after):
        with tempfile.TemporaryDirectory() as folder:
            repo(Path(folder), {path: before}, {path: after})
            return plan_check.changed(Path(folder), "main")

    def test_a_one_line_arrow_function_gives_the_bare_path(self):
        code = "const double = (x) => x * {0};\n"
        self.assertEqual(self.changed("a.js", code.format(2), code.format(3)), ["a.js"])

    def test_a_nested_function_stays_under_the_one_round_it(self):
        code = "export function outer() {{\n  const inner = () => {{\n    return {0};\n  }};\n  return inner();\n}}\n"
        found = self.changed("a.ts", code.format(1), code.format(2))
        self.assertTrue(found and all(shared([part], ["a.ts#outer"]) for part in found), found)

    def test_a_longer_fence_can_hold_a_shorter_one(self):
        doc = "## One\n\n````md\n```\n````\n\n## Two\n\n{0}\n"
        self.assertEqual(self.changed("a.md", doc.format("old"), doc.format("new")), ["a.md#two"])
