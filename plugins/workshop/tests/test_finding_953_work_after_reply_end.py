"""A merge waits on work made in a reply run's checkout after the run ended."""

import isolation  # noqa: F401
import tempfile
import unittest
from pathlib import Path

import test_land


class WorkAfterTheReplyEnded(unittest.TestCase):
    def test_it_holds_the_merge(self):
        for why in ("a commit not pushed", "an edit not committed"):
            with self.subTest(why), tempfile.TemporaryDirectory() as mine:
                case = test_land.Lands()
                case.setUp()
                self.addCleanup(case.doCleanups)
                case.reply(worktree=mine, branch="reply-branch")
                unpushed, changes = case.tools.unpushed, case.tools.changes
                if why == "a commit not pushed":
                    case.tools.unpushed = lambda work, branch, *tip: 1 if branch == "reply-branch" else unpushed(work, branch, *tip)
                else:
                    case.tools.changes = lambda work: [" M a.py"] if Path(work) == Path(mine) else changes(work)
                self.assertEqual(case.tick(), [])


if __name__ == "__main__":
    unittest.main()
