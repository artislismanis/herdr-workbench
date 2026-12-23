"""A run waiting for the usage limit to reset is neither quiet nor slow."""

import isolation  # noqa: F401
import unittest

from test_focus import NOW, World, ago


class UsageWait(World):
    def test_a_run_waiting_for_the_reset_prints_neither_line(self):
        run = self.run_(worktree=str(self.root / "work"), started_at=ago(60), resumes_at=NOW + 3600, held="The usage limit cut implement off.")
        self.log(run, 60)
        self.assertEqual(self.said("quiet") + self.said("slow_step"), "")


if __name__ == "__main__":
    unittest.main()
