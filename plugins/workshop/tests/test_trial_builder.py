"""A trial of the builder's model in your own `ticket.toml`, beside the trial of the lighter review."""

import isolation  # noqa: F401
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop import profiles, scoring  # noqa: E402
from fakes import Case  # noqa: E402

BUILD = {"model": "opus", "share": 50}
REVIEW = {"prompt": "ai-review-light.md", "again": "ai-re-review-light.md", "share": 50}
MINE = """ticket_stage = "Plan and Design"
steps = ["tasks", "implement", "qa", "proof", "ai-review", "pr-text", "open-pr", "ci", "copilot"]

[step.implement]
trial = { model = "opus", share = 50 }

[step.ai-review]
trial = { prompt = "ai-review-light.md", again = "ai-re-review-light.md", share = 50 }
"""


def drawing(arm):
    return mock.patch.object(scoring.RNG, "random", return_value={"trial": 0.1, "main": 0.9}[arm])


class Builder(Case):
    def setUp(self):
        super().setUp()
        folder, none = Path(tempfile.mkdtemp()), str(self.root / "none")
        (folder / "ticket.toml").write_text(MINE, encoding="utf-8")
        env = mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": str(folder), "WORKSHOP_REPOS": none, "WORKSHOP_PROMPTS": none})
        env.start()
        self.addCleanup(env.stop)

    def test_every_cell_keeps_both_trials(self):
        cells = profiles.table({}, self.root, "repo")
        self.assertEqual(set(cells), set(profiles.CELLS))
        for name, (_, pipeline, _) in cells.items():
            with self.subTest(name):
                by = {s["id"]: s for s in pipeline["steps"]}
                self.assertEqual((by["implement"]["trial"], by["ai-review"]["trial"]), (BUILD, REVIEW))

    def test_a_run_draws_a_half_for_each_trial_by_itself(self):
        for build, model in (("trial", "opus"), ("main", "sonnet")):
            for review in ("trial", "main"):
                with self.subTest(build=build, review=review):
                    self.setUp()
                    self.engine.store.note("repo", "prep-DE-1", "rated", risk="low", by="you", suggested="")
                    pipeline = profiles.table({}, self.root, "repo")["M-low"][1]
                    pipeline["steps"] = [s for s in pipeline["steps"] if s["kind"] == "agent"]
                    run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source, cell="M-low")
                    with drawing(build):
                        run = self.finish_agent(run, run.agent, "tasks", "VERDICT: READY\n")
                    self.assertEqual((self.tools.models[run.step_agent], self.tools.efforts[run.step_agent]), (model, "high"))
                    with drawing(review):
                        run = self.finish_agent(run, run.step_agent, "implement")
                    self.assertEqual({id: drawn["arm"] for id, drawn in run.arms.items()}, {"implement": build, "ai-review": review})


if __name__ == "__main__":
    unittest.main()
