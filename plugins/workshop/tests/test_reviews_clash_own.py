import isolation  # noqa: F401
import os
import unittest
from pathlib import Path
from unittest import mock

from fakes import Case
from workshop.pipeline import expand, validate

OWN_FIX = """steps = ["fix-conflict", "ai-review", "ci"]

[step.ai-review]
then.CHANGES_NEEDED = { goto = "fix-conflict", max = 1 }

[step.ci]
then.FAILED = { goto = "fix-conflict", max = 2 }
"""


class OwnClashReview(Case):
    """A review in your own `fix-conflict` is not one of the pair, though it shares the id."""

    def setUp(self):
        super().setUp()
        own, none = self.root / "own-pipelines", str(self.root / "none")
        own.mkdir()
        (own / "fix-conflict.toml").write_text(OWN_FIX, encoding="utf-8")
        env = mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": str(own), "WORKSHOP_REPOS": none, "WORKSHOP_PROMPTS": none})
        env.start()
        self.addCleanup(env.stop)

    def at_the_clash_review(self):
        pipeline = validate(expand({"steps": ["implement", "ai-review", "security"]}, "mine"))
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        run = self.finish_agent(run, run.step_agent, "implement")
        run = self.finish_agent(run, run.step_agent, "ai-review", "VERDICT: PASS\n")
        self.engine._add_clash_fix(run, Path(run.worktree), "newbase", ["app.py"])
        run = self.engine.advance(run)
        self.assertEqual(run.current["id"], "fix-conflict", run.reason)
        return self.finish_agent(run, run.step_agent or run.agent, "fix-conflict", "VERDICT: FIXED\n")

    def test_it_reads_the_fix_and_where_md_leaves_the_pair_out(self):
        run = self.at_the_clash_review()
        self.assertEqual((run.current["id"], bool(run.current.get("clash")), run.status), ("ai-review", True, "running"), run.reason)
        where = (self.engine.store.files(run) / "where.md").read_text(encoding="utf-8")
        self.assertIn("- CHANGES_NEEDED: goes back to fix-conflict", where)


if __name__ == "__main__":
    unittest.main()
