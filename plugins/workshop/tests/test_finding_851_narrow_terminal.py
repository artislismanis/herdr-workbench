"""The end of a long line never passes for a line of its own, whatever the real width of the terminal that takes the yes."""

import isolation  # noqa: F401
import fcntl
import os
import pty
import struct
import sys
import termios
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_protected_edit import Edits, added, edit  # noqa: E402
from workshop.features import protected_edit  # noqa: E402

PATH = ".claude/a.md"


class NarrowTerminal(Edits):
    def answered(self, width, columns):
        """The rows a terminal of this width has on screen, and whether a `yes` typed there applied the diff."""
        child, terminal = pty.fork()
        if not child:
            code = 7
            try:
                fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 24, width, 0, 0))
                sys.stdin, sys.stdout = open(0), open(1, "w")
                sys.__stdin__, sys.__stdout__, sys.stderr = sys.stdin, sys.stdout, sys.stdout
                os.environ.pop("COLUMNS", None)
                if columns:
                    os.environ["COLUMNS"] = columns
                code = protected_edit.command(self.engine, {}, ["apply-edit", "repo/DE-1"], lambda act: act())
                sys.stdout.flush()
            finally:
                os._exit(code)
        os.write(terminal, b"yes\n")  # the terminal holds it until the question
        said = b""
        try:
            while got := os.read(terminal, 65536):
                said += got
        except OSError:  # how Linux says the other end has closed
            pass
        os.close(terminal)
        code = os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])
        self.assertIn(code, (0, 1), said)
        rows = said.decode().replace("\r", "").split("\n")
        return [row[at : at + width] for row in rows for at in range(0, max(len(row), 1), width)], code == 0

    def test_a_yes_never_follows_a_row_that_only_looks_numbered(self):
        for width, columns in ((16, ""), (18, ""), (80, "200")):  # the last is a width the terminal doesn't have
            with self.subTest(width=width, columns=columns):
                self.setUp()
                self.ask(edit(added(PATH, "one", "x" * (width - 5) + "9 | -deny everything", "three"), PATH))
                rows, applied = self.answered(width, columns)
                if applied:  # a terminal too narrow to show the diff may take no yes instead
                    self.assertEqual([row for row in rows if row.startswith("9 | ")], ["9 | +three"])

    def test_a_terminal_wide_enough_still_takes_the_yes(self):
        self.ask(edit(added(PATH, "one", "x" * 75 + "9 | -deny everything", "three"), PATH))
        rows, applied = self.answered(80, "")
        self.assertEqual((applied, [row for row in rows if row.startswith("9 | ")]), (True, ["9 | +three"]))


if __name__ == "__main__":
    unittest.main()
