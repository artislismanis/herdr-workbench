import isolation  # noqa: F401
import tempfile
import unittest

from workshop import shell
from workshop.learn import _kind


class RawToolErrors(unittest.TestCase):
    def test_a_failed_git_command_parked_as_it_came_has_a_kind(self):
        with tempfile.TemporaryDirectory() as empty:
            for argv in (("git", "push"), ("git", "merge", "nothing")):
                with self.assertRaises(shell.ToolError) as caught:
                    shell.run(*argv, cwd=empty)
                self.assertNotEqual(_kind(str(caught.exception)), "other", str(caught.exception))

    def test_a_failed_command_with_a_subcommand_has_a_kind(self):
        self.assertNotEqual(_kind("gh pr view failed: HTTP 404"), "other")


if __name__ == "__main__":
    unittest.main()
