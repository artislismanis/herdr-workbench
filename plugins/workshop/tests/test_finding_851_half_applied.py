"""An apply that fails or is cut off partway never leaves a protected file changed while the agent and the log say it wasn't."""

import isolation  # noqa: F401
import subprocess
import unittest
from unittest import mock

from test_protected_edit import SETTINGS, Edits, added, diff, edit
from workshop.__main__ import advance_all

REAL = subprocess.run
LOOKS = ("--check", "--numstat", "--cached")


def cut_off(args, *more, **kwargs):
    """git writes the files, then workshop is stopped, as by ctrl+c or a shutdown."""
    done = REAL(args, *more, **kwargs)
    if args[0] == "git" and "apply" in args and not any(look in args for look in LOOKS):
        raise KeyboardInterrupt
    return done


class HalfApplied(Edits):
    def test_a_write_that_fails_partway_changes_no_file(self):
        self.put(".claude/z/b.md", "x\n")
        self.ask(edit(diff(SETTINGS, "{}", "[]") + added(".claude/z/c.md", "x"), SETTINGS, ".claude/z/c.md"))
        folder = self.work / ".claude/z"
        folder.chmod(0o555)
        try:
            self.assertEqual(self.yes()[0], 1)
        finally:
            folder.chmod(0o755)
        self.assertEqual(self.text(), "{}\n")

    def test_a_yes_cut_off_after_the_write_is_not_reported_as_unapplied(self):
        digest = self.ask().edit_digest
        with mock.patch("subprocess.run", cut_off), self.assertRaises(KeyboardInterrupt):
            self.command(digest)
        self.assertEqual(self.text(), '{"a": 1}\n')
        try:
            self.command(digest)
        except KeyError:
            pass  # the first yes may already count
        advance_all(self.engine)
        said = "\n".join([*(path.read_text() for path in self.kept().glob("prompt-*.md")), *(prompt[-1] for prompt in self.tools.prompts)])
        self.assertNotIn("was not applied", said)
        self.assertEqual(len(self.events("protected_edit_applied")), 1)


if __name__ == "__main__":
    unittest.main()
