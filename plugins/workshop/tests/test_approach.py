import isolation  # noqa: F401
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import profiles  # noqa: E402
from workshop.pipeline import load, prompt_text  # noqa: E402
from fakes import Case  # noqa: E402

ASKS = "add a section headed `## Approach`"
SKIPS = "leave `## Approach` out, unless the plan touches a lock, a deletion, permissions or money"
WEIGHS = (
    "two or three real ways", "the smallest change that works", "what the repo or its tools already have",
    "a crash halfway", "two runs at once", "a slow or failed call", "odd input", "how many cases it must list by hand",
    "Which open tickets touch the same part", "where the code is going", "cost to keep", "still be there",
    "Pick one, say why", "prove the pick wrong",
)


class Approach(Case):
    def planned(self, pipeline=None, cell="", key="DE-1"):
        run = self.engine.start("repo", key, self.root, "main", pipeline or load("ticket"), self.source, cell=cell)
        return run, (self.engine.store.files(run) / "prompt-tasks-1.md").read_text(encoding="utf-8")

    def test_every_cell_but_the_small_low_risk_one_asks_in_full(self):
        for n, cell in enumerate(("", *profiles.CELLS)):
            with self.subTest(cell=cell):
                _, text = self.planned(cell=cell, key=f"DE-{n}")
                self.assertIn(ASKS, text)
                for words in WEIGHS:
                    self.assertIn(words, text, words)
                self.assertEqual(SKIPS in text, cell == "S-low")

    def test_a_floor_brings_the_full_section_back(self):
        floor = profiles.floor_in("profile-floor: M-medium")
        cell, _, pipeline, _ = profiles.choose({}, "S", "low", floor=floor)
        _, text = self.planned(pipeline, cell)
        self.assertIn(ASKS, text)
        self.assertNotIn(SKIPS, text)

    def test_an_analysis_plan_is_not_asked(self):
        _, text = self.planned(load("analysis"), "analysis-S")
        self.assertNotIn("## Approach", text)

    def test_a_method_of_your_own_and_a_rejected_plan_are_still_asked(self):
        with tempfile.TemporaryDirectory() as mine:
            for name in ("tasks.md", "revise.md"):
                (Path(mine) / name).write_text("Plan it our way.\n")
            with mock.patch.dict("os.environ", {"WORKSHOP_PROMPTS": mine}):
                run, text = self.planned(load("gated"), "S-low")
                run = self.finish_agent(run, run.agent, "tasks", "VERDICT: READY\n")
                run = self.engine.reject(run, "Smaller.")
                again = (self.engine.store.files(run) / "prompt-tasks-2.md").read_text(encoding="utf-8")
        for found in (text, again):
            self.assertIn("Plan it our way.", found)
            self.assertIn(ASKS, found)
            self.assertIn(SKIPS, found)


class Builder(unittest.TestCase):
    def test_the_builder_can_leave_the_pick_with_a_reason(self):
        text = prompt_text("implement.md")
        self.assertIn("`## Approach`", text)
        self.assertIn("choose another way, with your reason under `## Departures`", text)


if __name__ == "__main__":
    unittest.main()
