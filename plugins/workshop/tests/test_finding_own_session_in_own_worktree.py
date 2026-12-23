"""A session of yours in a worktree that no run uses is not a run agent."""

import isolation  # noqa: F401
import unittest

from test_acting_process import CAUSE, Stand


class OwnWorktree(Stand):
    def test_your_own_session_in_a_worktree_of_no_run_is_not_refused(self):
        mine = self.home / ".herdr" / "worktrees" / "r" / "mine"
        mine.mkdir(parents=True)
        done = self.agent(CAUSE, cwd=mine)
        self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()
