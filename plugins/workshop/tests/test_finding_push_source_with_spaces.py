"""The `pre-push` hook of a run's worktree refuses a base branch, whatever text names the commit pushed."""

import isolation  # noqa: F401
import unittest

import test_base_push_hook as base


class SourceWithSpaces(unittest.TestCase):
    setUp, keep, at, shell, assert_refused = base.Hook.setUp, base.Hook.keep, base.Hook.at, base.Hook.shell, base.Hook.assert_refused

    def test_a_source_that_holds_a_space_does_not_reach_a_base_branch(self):
        self.keep()
        for script in ("git push origin 'HEAD^{/the run}:main'", "git push origin ':/the run:main'"):
            with self.subTest(script=script):
                self.assert_refused(script)


if __name__ == "__main__":
    unittest.main()
