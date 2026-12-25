"""The Principal brief and workbench.md let an agent write to the person only for a decision or a step they can take right then."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_lead_never_builds import section  # noqa: E402
from workshop.tools import lead_brief  # noqa: E402

WORKBENCH = (Path(__file__).resolve().parents[3] / "claude" / "rules" / "workbench.md").read_text(encoding="utf-8")
NOT_READY = "Never offer work that isn't ready, not even as one option of a question."


class ContactRules(unittest.TestCase):
    def holds(self, text, *wanted):
        for words in wanted:
            with self.subTest(wanted=words):
                self.assertIn(words, text)

    def test_the_principal_writes_for_a_decision_or_a_step_that_is_ready(self):
        self.holds(
            section(lead_brief(""), "When to write to the person", "##"),
            "Write to the person for two things only. One is a decision that is theirs. The other is a step they can take right then.",
            "Do each check behind a decision or a step before you bring it.",
            "Give a step with its exact command or click.",
            NOT_READY,
        )

    def test_four_things_stay_as_they_are(self):
        rule = section(lead_brief(""), "When to write to the person", "##")
        self.holds(
            rule.partition("Four things stay as they are:")[2],
            "Answer what the person asks.",
            "Say plainly when a mistake of yours affects them.",
            "Give the catch-up as the chat opens",
            "Keep the list of open decisions",
        )

    def test_a_look_and_the_hourly_review_follow_the_rule(self):
        job = section(lead_brief(""), "Drive delivery", "##")
        self.assertNotIn("Report what changed and nothing else.", job)
        self.holds(job, '7. Write to the person only as under "When to write to the person".', "With nothing for them to do, end the look in one short line.")
        self.holds(next(line for line in job.splitlines() if "do the hourly review" in line), "Keep the review to yourself. End it as step 7 below says.")

    def test_every_other_session_has_the_rule_and_still_answers(self):
        self.holds(
            section(WORKBENCH, "When to write to me", "##"),
            "Write to me for two things only: a decision that is mine, or a step I can take right then.",
            "Do each check behind it first, and give a step with its exact command or click.",
            NOT_READY,
            "Still answer what I ask",
            "say plainly when a mistake of yours affects me",
        )


if __name__ == "__main__":
    unittest.main()
