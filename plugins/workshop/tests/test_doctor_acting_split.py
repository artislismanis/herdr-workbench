"""The doctor wants the acting rules in an agent's launch flags and not in the checkout's local settings."""

import isolation  # noqa: F401
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workshop.doctor import unguarded  # noqa: E402
from workshop.tools import acting_rules, agent_settings, keep_on_resume  # noqa: E402


class Split(unittest.TestCase):
    def gap(self, lacking: str = "") -> str:
        work = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q", str(work)], check=True)
        file = keep_on_resume(work, "", "", base="main")
        flags = [rule for rule in agent_settings(work, base="main")["permissions"]["deny"] if rule != lacking]
        held = {"permissions": {"deny": flags}, "autoMemoryEnabled": False}
        with mock.patch("workshop.doctor.Tools") as fake, mock.patch("workshop.doctor.token_gap", return_value=""):
            fake().launched_settings.return_value = held
            fake().local_settings.return_value = file
            fake().offered_tools.return_value = []
            return unguarded(work, "p", 0, "main")

    def test_flags_with_the_acting_rules_and_a_file_without_them_leave_no_gap(self):
        self.assertEqual(self.gap(), "")

    def test_flags_that_lack_an_acting_rule_are_a_gap(self):
        self.assertIn("the deny list is missing from its process", self.gap(acting_rules()[0]))


if __name__ == "__main__":
    unittest.main()
