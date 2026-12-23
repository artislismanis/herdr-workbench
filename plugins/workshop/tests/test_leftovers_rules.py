"""The Lead brief, the prompt of each checker step and workbench.md give agents the same rule on their leftovers."""

import isolation  # noqa: F401
import sys
import tomllib
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_own_folders import refused  # noqa: E402
from workshop.engine_base import LEFTOVERS, TEST_COPY, step_prompt  # noqa: E402
from workshop.features import leftovers  # noqa: E402
from workshop.pipeline import STEPS, load  # noqa: E402
from workshop.store import Run  # noqa: E402
from workshop.tools import agent_settings, refuses_acting  # noqa: E402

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
            self.assertIn(TEST_COPY, self.prompt(steps[name] | {"id": name}), name)
        self.assertNotIn(LEFTOVERS, self.prompt(steps["implement"] | {"id": "implement"}))
        self.assertIn(LEFTOVERS, LEAD)
        self.assertIn(LEFTOVERS, WORKBENCH)

    def test_the_lead_passes_the_rule_to_each_helper_that_checks(self):
        self.assertIn(f"- {LEFTOVERS}", LEAD)
        self.assertIn("- Put these rules in the task of each helper that checks work.", LEAD)

    def test_the_lead_passes_the_command_too(self):
        line = next(line for line in LEAD.splitlines() if "how to make a test copy" in line)
        for part in (f"workshop {leftovers.COMMAND} <repo>/<key> <commit> <name>", "git merge --no-commit", "Edits and new files with no such merge keep it too.", "saves what it wants to keep outside the copy"):
            self.assertIn(part, line)
        self.assertIn("Edits and new files with no such merge keep it too. Save what you want to keep outside the copy.", TEST_COPY)

    def test_workbench_asks_about_a_persons_work_and_lone_commits_but_not_your_own_copies(self):
        rule = next(line for line in WORKBENCH.splitlines() if "Still ask before" in line)
        self.assertIn("anything a person made", rule)
        self.assertIn("commits found nowhere else", rule)
        self.assertIn("outside your own test copies", rule)

    def test_a_step_agent_may_run_the_command(self):
        said = TEST_COPY.split("`")[1].replace("<repo>/<key>", "r/7")
        self.assertTrue(said.startswith(f"workshop {leftovers.COMMAND} r/7 "))
        for changes_nothing in (False, True):
            deny = agent_settings(Path("/w"), base="main", changes_nothing=changes_nothing)["permissions"]["deny"]
            for command, stopped in ((said, False), ("workshop approve r/7", True), ("workshop drop r/7", True)):
                self.assertEqual((refuses_acting(command), bool(refused(deny, "Bash", command))), (stopped, stopped), command)


if __name__ == "__main__":
    unittest.main()
