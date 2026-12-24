"""The docs send a person to run skill-evals by hand against their own branch."""
import isolation  # noqa: F401
import re
import unittest
from pathlib import Path

DOC = Path(__file__).resolve().parents[3] / "docs/reference/skill-evals.md"


class HandRun(unittest.TestCase):
    def test_the_documented_command_names_the_branch(self):
        commands = re.findall(r"gh workflow run skill-evals\.yml[^`\n]*", DOC.read_text(encoding="utf-8"))
        self.assertTrue(commands)
        for command in commands:
            # without a ref gh runs the default branch, not the change under test
            self.assertRegex(command, r" (--ref|-r)[ =]\S+")
