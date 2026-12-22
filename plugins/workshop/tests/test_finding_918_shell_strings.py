import isolation  # noqa: F401
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.features import plan_check  # noqa: E402
from test_plan_check import repo  # noqa: E402


class ShellStrings(unittest.TestCase):
    def test_a_changed_shell_line_that_is_no_comment_is_never_dropped(self):
        for label, code in (
            ("an escaped quote in $''", "x=$'it\\'s'\necho '\n# {0}\n'\n"),
            ("a comment after a semicolon", "echo a;# it's\necho '\n# {0}\n'\n"),
            ("quotes nested in a command", "x=\"$(grep '\"' f)\"\ny='\n# {0}\n'\n"),
            ("a heredoc inside a quoted command", "x=\"$(cat <<'EOF'\nsay \"hi\n# {0}\nEOF\n)\"\n"),
            ("two heredocs on a line", "cat <<A <<B\nA\n# {0}\nB\n"),
            ("an end word with a space", "cat <<\"END OF\"\n# {0}\nEND OF\n"),
            ("an end word that is a number", "cat <<'1'\n# {0}\n1\n"),
            ("a line joined to the one above", "echo a\\\n#{0}\n"),
        ):
            with self.subTest(label), tempfile.TemporaryDirectory() as folder:
                repo(Path(folder), {"a.sh": code.format(1)}, {"a.sh": code.format(2)})
                self.assertEqual(plan_check.changed(Path(folder), "main"), ["a.sh"])
