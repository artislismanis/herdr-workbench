import isolation  # noqa: F401
import tempfile
import unittest

from workshop import shell
from workshop.engine_base import word_of
from workshop.reasons import of


class RawToolErrors(unittest.TestCase):
    def test_a_failed_git_command_held_as_it_came_counts_as_a_tool_error(self):
        with tempfile.TemporaryDirectory() as empty:
            for argv in (("git", "push"), ("git", "merge", "nothing")):
                with self.assertRaises(shell.ToolError) as caught:
                    shell.run(*argv, cwd=empty)
                self.assertEqual(("tool", "tool error"), (word_of(caught.exception), of(word_of(caught.exception)).group))

    def test_any_other_error_counts_as_other(self):
        self.assertEqual("other", word_of(ValueError("gh pr view failed: HTTP 404")))


if __name__ == "__main__":
    unittest.main()
