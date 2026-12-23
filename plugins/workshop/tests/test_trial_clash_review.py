import isolation  # noqa: F401
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop import scoring  # noqa: E402
from workshop.pipeline import expand, validate  # noqa: E402
from fakes import Case  # noqa: E402

OWN_FIX = """steps = ["fix-conflict", "ai-review", "ci"]

[step.ai-review]
then.CHANGES_NEEDED = { goto = "fix-conflict", max = 1 }

[step.ci]
then.FAILED = { goto = "fix-conflict", max = 2 }
"""


class ClashReview(Case):
    def setUp(self):
        super().setUp()
        none = str(self.root / "none")
        own = self.root / "own-pipelines"
        own.mkdir()
        (own / "fix-conflict.toml").write_text(OWN_FIX, encoding="utf-8")
        env = mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": str(own), "WORKSHOP_REPOS": none, "WORKSHOP_PROMPTS": none})
        env.start()
        self.addCleanup(env.stop)

    def test_your_own_review_of_a_clash_fix_starts_on_a_run_that_drew_the_trial(self):
        trial = {"model": "sonnet", "share": 50}
        pipeline = validate(expand({"steps": ["implement", "ai-review", "security"], "step": {"ai-review": {"model": "opus", "trial": trial}}}, "mine"))
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        with mock.patch.object(scoring.RNG, "random", return_value=0.1):
            run = self.finish_agent(run, run.step_agent, "implement")
        run = self.finish_agent(run, run.step_agent, "ai-review", "VERDICT: PASS\n")
        self.engine._add_clash_fix(run, Path(run.worktree), "newbase", ["app.py"])
        run = self.engine.advance(run)
        self.assertEqual(run.current["id"], "fix-conflict", run.reason)
        run = self.finish_agent(run, run.step_agent or run.agent, "fix-conflict", "VERDICT: FIXED\n")
        self.assertEqual((run.current["id"], run.status), ("ai-review", "running"), run.reason)


if __name__ == "__main__":
    unittest.main()
