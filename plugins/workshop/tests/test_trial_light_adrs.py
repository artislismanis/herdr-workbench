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

TRIAL = {"prompt": "ai-review-light.md", "again": "ai-re-review-light.md", "share": 50}


class LightReviewAndAdrs(Case):
    def setUp(self):
        super().setUp()
        none = str(self.root / "none")
        env = mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": none, "WORKSHOP_REPOS": none, "WORKSHOP_PROMPTS": none})
        env.start()
        self.addCleanup(env.stop)

    def test_the_light_review_isnt_told_an_adr_contradiction_blocks(self):
        self.engine.keeps_adrs = lambda run: True
        self.tools.files_at = {("origin/main", "docs/adr/0001-keep.md"): "# Keep it\n\nPaths: `app.py`\n"}
        self.tools.touched_files = ["app.py"]
        pipeline = validate(expand({"steps": ["implement", "ai-review", "pr-text"], "step": {"ai-review": {"model": "opus", "trial": TRIAL}}}, "mine"))
        self.engine.store.note("repo", "prep-DE-1", "rated", risk="low", by="you", suggested="")
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        with mock.patch.object(scoring.RNG, "random", return_value=0.1):
            run = self.finish_agent(run, run.step_agent, "implement")
        text = (self.engine.store.files(run) / "prompt-ai-review-1.md").read_text(encoding="utf-8")
        self.assertIn("docs/adr/0001-keep.md", text)
        self.assertNotIn("contradicts one of these ADRs is a `blocking` finding", text)


if __name__ == "__main__":
    unittest.main()
