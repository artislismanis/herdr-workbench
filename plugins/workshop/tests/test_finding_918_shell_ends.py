import isolation  # noqa: F401
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.features import plan_check  # noqa: E402
from test_plan_check import repo  # noqa: E402


class ShellEnds(unittest.TestCase):
    def test_a_shell_line_is_named_by_the_function_it_is_in(self):
        for label, code, found in (
            ("after a redirected function", "f() {{\n  :\n}} >&2\necho {0}\ng() {{\n  :\n}}\n", ["a.sh"]),
            ("in the function after it", "f() {{\n  :\n}} >&2\ng() {{\n  echo {0}\n}}\n", ["a.sh"]),
            ("in a heredoc", "cat <<EOF\nf() {{\n  {0}\n}}\nEOF\n", ["a.sh"]),
            ("after a brace in a heredoc", "f() {{\n  cat <<EOF\n{{\n}}\nEOF\n  echo {0}\n}}\n", ["a.sh"]),
        ):
            with self.subTest(label), tempfile.TemporaryDirectory() as folder:
                repo(Path(folder), {"a.sh": code.format(1)}, {"a.sh": code.format(2)})
                self.assertEqual(plan_check.changed(Path(folder), "main"), found)
