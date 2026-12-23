"""The end of a long line never passes for a line of its own, in a terminal that draws characters such as `§` two columns wide."""

import isolation  # noqa: F401
import contextlib
import io
import sys
import unicodedata
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_protected_edit import Edits, added, edit, typing  # noqa: E402
from workshop.features import protected_edit  # noqa: E402

PATH = ".claude/a.md"
WIDTH = 80


def takes(c):
    """The columns of a character in a terminal set to draw the ambiguous ones wide, such as GNU screen with `cjkwidth on`."""
    return 0 if unicodedata.combining(c) else 2 if unicodedata.east_asian_width(c) in "WFA" else 1


def on_screen(text):
    """The rows such a terminal shows, as it wraps each one that is too long."""
    rows = []
    for line in text.split("\n"):
        row, used = "", 0
        for c in line:
            if used + takes(c) > WIDTH:
                rows.append(row)
                row, used = "", 0
            row, used = row + c, used + takes(c)
        rows.append(row)
    return rows


class AmbiguousWidth(Edits):
    def test_a_yes_never_follows_a_row_that_only_looks_numbered(self):
        for c in "§é°Жα":
            with self.subTest(c):
                self.assertEqual(takes(c), 2)
                self.setUp()
                self.ask(edit(added(PATH, "one", "x" + c * 37 + "9 | -deny everything", "three"), PATH))
                said = io.StringIO()
                with typing("yes", WIDTH), contextlib.redirect_stdout(said):
                    code = protected_edit.command(self.engine, {}, ["apply-edit", "repo/DE-1"], lambda act: act())
                if code == 0:  # a yes that is refused applies nothing, so it can't mislead
                    self.assertEqual([row for row in on_screen(said.getvalue()) if row.startswith("9 | ")], ["9 | +three"])


if __name__ == "__main__":
    unittest.main()
