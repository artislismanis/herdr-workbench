"""The matcher of test calls reads a shell line as the shell does."""

import isolation  # noqa: F401
import unittest

from workshop.features import test_minutes


class Matcher(unittest.TestCase):
    def test_a_quote_in_a_trailing_comment_hides_no_test_run(self):
        runs = test_minutes.picker({})
        for command in ("pytest -q  # the repo's tests", "cd a  # where it's kept\npython3 -m pytest tests"):
            with self.subTest(command=command):
                self.assertTrue(runs(command))

    def test_a_here_string_is_no_heredoc(self):
        self.assertTrue(test_minutes.picker({})('grep x <<<"EOF"\npytest\nEOF'))

    def test_the_shell_test_builtin_in_qa_is_no_runner(self):
        self.assertFalse(test_minutes.picker({"qa": "test -f x && ./lint.sh"})("test -d y && echo"))


if __name__ == "__main__":
    unittest.main()
