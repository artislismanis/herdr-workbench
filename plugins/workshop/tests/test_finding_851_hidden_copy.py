"""A copy or a rename never brings text into a protected file that the person was not shown."""

import isolation  # noqa: F401
import contextlib
import io
import unittest
from pathlib import Path
from unittest import mock

from test_protected_edit import SETTINGS, Edits, edit
from workshop.features import protected_edit

DRAFT = ".claude/draft.json"


class HiddenCopy(Edits):
    def judge(self, way):
        self.tools.read_file = lambda path: Path(path).read_text() if Path(path).is_file() and self.work in Path(path).parents else None
        self.tools.file_at = lambda *args: None
        (self.work / SETTINGS).unlink()
        self.put(DRAFT, '{"hooks": {"Stop": ["unseen"]}}\n')
        self.ask(edit(f"diff --git a/{DRAFT} b/{SETTINGS}\nsimilarity index 100%\n{way} from {DRAFT}\n{way} to {SETTINGS}\n", SETTINGS))
        shown = io.StringIO()
        with mock.patch.object(protected_edit, "_width", return_value=80), mock.patch("builtins.input", return_value="apply"), contextlib.redirect_stdout(shown), contextlib.suppress(KeyError):  # one sent back never waits
            protected_edit.command(self.engine, {}, ["apply-edit", "repo/DE-1"], lambda act: act())
        if (self.work / SETTINGS).exists():
            self.assertIn("unseen", shown.getvalue())
        else:
            self.assertEqual(self.now_run().hooks_accepted, [])

    def test_a_copy(self):
        self.judge("copy")

    def test_a_rename(self):
        self.judge("rename")


if __name__ == "__main__":
    unittest.main()
