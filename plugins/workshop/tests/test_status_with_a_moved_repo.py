import isolation  # noqa: F401
import unittest

import test_engine_dropping as dropping


class StatusWithAMovedRepo(dropping.Case):
    TOOLS = dropping.RealGit

    def test_a_repo_that_has_moved_still_gives_a_line(self):
        run = self.stopped(repo_path=str(self.root / "moved"), stands="finished", landed="green", resolving=True, fixing=True, left_unpushed=2, worktree="")
        self.assertIsInstance(self.engine.unpushed_left(run), str)


if __name__ == "__main__":
    unittest.main()
