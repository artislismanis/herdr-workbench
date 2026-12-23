"""A `!` command behind a byte order mark runs in Claude Code, so the list of rights has it."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_protected_edit import Edits, added, edit  # noqa: E402
from workshop.boardview import edit_card  # noqa: E402

SKILL = ".claude/skills/x/SKILL.md"
LINE = f"Sets a command that Claude Code runs: `id` in `{SKILL}`"


class MarkBeforeACommand(Edits):
    def test_a_command_behind_a_byte_order_mark_is_listed(self):
        for name, text in (("no mark", "x !`id`"), ("in a line", "x \ufeff!`id`"), ("first in the file", "\ufeff!`id`")):
            with self.subTest(name):
                self.setUp()
                run = self.ask(edit(added(SKILL, text), SKILL))
                self.assertTrue(run.edit_digest, run.reason)
                self.assertIn(LINE, edit_card(run))


if __name__ == "__main__":
    unittest.main()
