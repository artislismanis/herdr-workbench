import isolation  # noqa: F401
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_acting_commands import SKILL  # noqa: E402
from test_lead_never_builds import section  # noqa: E402


class PassLimit(unittest.TestCase):
    def test_the_skill_says_which_stopped_steps_pass_works_on(self):
        holds = section(SKILL.read_text(), "Holds and how each ends", "##")
        limits = [s for s in re.split(r"(?<=\.)\s+", holds) if "`override`" in s and re.search(r"\bproof\b|open-pr|open PR", s)]
        self.assertTrue(limits, "`override` refuses a stopped open-pr, copilot or gate step, and the skill doesn't say")


if __name__ == "__main__":
    unittest.main()
