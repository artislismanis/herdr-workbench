"""A panel that fails to start on the first round of `ai-review` doesn't start on a later one."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_panel import Panel, report  # noqa: E402
from workshop.shell import ToolError  # noqa: E402


class LateStart(Panel):
    def test_a_later_round_starts_none_after_a_failed_start(self):
        commit_tree = self.tools.commit_tree

        def fail_once(*args):
            self.tools.commit_tree = commit_tree
            raise ToolError("index locked")

        self.tools.commit_tree = fail_once
        run = self.first_done(report(("blocking", "it breaks")) + "VERDICT: CHANGES_NEEDED\n")
        run = self.finish_agent(run, run.step_agent or run.agent, "implement")
        self.assertEqual(run.current["id"], "ai-review")
        self.assertEqual(getattr(self.tools, "reviewers", []), [])


if __name__ == "__main__":
    unittest.main()
