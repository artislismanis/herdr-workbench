import isolation  # noqa: F401
import unittest
from pathlib import Path

import test_reviews_clash_own as own
from workshop.pipeline import expand, validate


class OwnClashAgain(own.OwnClashReview):
    """A second round of a review in your own `fix-conflict` starts at what its first round read."""

    test_it_reads_the_fix_and_where_md_leaves_the_pair_out = None  # the parent file runs it

    def test_its_second_round_starts_at_its_own_first(self):
        pipeline = validate(expand({"steps": ["implement", "ai-review", "ci"]}, "mine"))
        self.tools.tree = "built"
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        for step, said in (("implement", []), ("ai-review", ["VERDICT: PASS\n"])):
            run = self.finish_agent(run, run.step_agent or run.agent, step, *said)
        self.engine._add_clash_fix(run, Path(run.worktree), "newbase", ["app.py"])
        run = self.engine.advance(run)
        for tree, step, said in (("fix1", "fix-conflict", "FIXED"), ("fix1", "ai-review", "CHANGES_NEEDED"), ("fix2", "fix-conflict", "FIXED")):
            self.tools.tree = tree
            run = self.finish_agent(run, run.step_agent or run.agent, step, f"VERDICT: {said}\n")
        self.assertEqual((run.current["id"], bool(run.current.get("clash"))), ("ai-review", True), run.reason)
        self.assertEqual(self.tools.packs_built[-1][:2], ("fix1", "fix2"))


if __name__ == "__main__":
    unittest.main()
