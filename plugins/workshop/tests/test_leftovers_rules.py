"""The Lead brief, the prompt of each checker step and workbench.md give agents the same rule on their leftovers."""

import isolation  # noqa: F401
import sys
import tomllib
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_base import LEFTOVERS, step_prompt  # noqa: E402
from workshop.pipeline import STEPS, load  # noqa: E402
from workshop.store import Run  # noqa: E402

PLUGIN = Path(__file__).resolve().parents[1]
LEAD = (PLUGIN / "lead-chat.md").read_text(encoding="utf-8")
WORKBENCH = (PLUGIN.parents[1] / "claude" / "rules" / "workbench.md").read_text(encoding="utf-8")


class Rules(unittest.TestCase):
    def prompt(self, step):
        return step_prompt(Run(repo="r", key="7", repo_path="", base="main", pipeline=load("ticket")), step, "Do it.", {})

    def test_all_three_say_the_same_sentence(self):
        steps = tomllib.loads(STEPS.read_text(encoding="utf-8"))["step"]
        for name in ("ai-review", "independent-review", "security", "evidence"):
            self.assertIn(LEFTOVERS, self.prompt(steps[name] | {"id": name}), name)
        self.assertNotIn(LEFTOVERS, self.prompt(steps["implement"] | {"id": "implement"}))
        self.assertIn(LEFTOVERS, LEAD)
        self.assertIn(LEFTOVERS, WORKBENCH)

    def test_the_lead_passes_the_rule_to_each_helper_that_checks(self):
        self.assertIn(f"- {LEFTOVERS}", LEAD)
        self.assertIn("- Put these rules in the task of each helper that checks work.", LEAD)

    def test_workbench_asks_about_a_persons_work_and_lone_commits_but_not_your_own_copies(self):
        rule = next(line for line in WORKBENCH.splitlines() if "Still ask before" in line)
        self.assertIn("anything a person made", rule)
        self.assertIn("commits found nowhere else", rule)
        self.assertIn("outside your own test copies", rule)


if __name__ == "__main__":
    unittest.main()
