"""A delivery you dropped during a rework leaves your own session free to edit protected files, as it was after the handover."""

import isolation  # noqa: F401
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fakes import OnAPr  # noqa: E402
from workshop.store import Run  # noqa: E402


class Dropped(OnAPr):
    def rules(self) -> list[str]:
        """The rules on protected files in the local settings of the worktree."""
        deny = json.loads(self.tools.local).get("permissions", {}).get("deny", [])
        return [rule for rule in deny if rule.endswith(("/**/.mcp.json)", "/**/.claude/**)"))]

    def reworked(self) -> Run:
        """A run handed over once, that stopped in its rework."""
        self.tools.work.mkdir()
        self.tools.pr = ""
        steps = [{"id": "implement", "kind": "agent", "prompt": "implement.md"}, {"id": "open-pr", "kind": "draft_pr"}]
        run = self.engine.start("r", "7", self.root, "main", {"name": "x", "steps": steps}, self.source)
        (self.engine.store.files(run) / "implement.md").write_text("Done\n")
        self.tools.statuses[run.agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual((run.status, self.rules()), ("done", []))
        (self.engine.store.files(run) / "rework.md").write_text("Rename x to y.")
        self.tools.pr = {"isDraft": True, "state": "OPEN"}
        run = self.engine.rework(run)
        self.assertEqual(run.status, "running")
        self.engine._park(run, "The rework is stuck.", "broken")
        self.engine.save(run)
        return run

    def dropped(self, run: Run) -> None:
        run = self.engine.drop(run, "I'll finish it by hand.")
        self.assertEqual((run.landed, run.worktree), ("dropped", str(self.tools.work)))
        self.assertEqual(self.rules(), [])

    def test_a_kept_checkout_is_left_without_the_rule(self):
        run = self.reworked()
        self.tools.changes = lambda *_: ["src/app.py"]
        self.dropped(run)

    def test_one_that_a_finished_reply_shares_is_too(self):
        run = self.reworked()
        self.engine.store.save(Run(repo="r", key="reply-7", repo_path=str(self.root), base="main", pipeline=run.pipeline, worktree=run.worktree, pr=self.URL, replying=True, status="done"))
        self.dropped(run)


if __name__ == "__main__":
    unittest.main()
