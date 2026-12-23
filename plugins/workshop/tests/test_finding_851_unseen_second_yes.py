"""A yes on the board after a cut-off never writes text that the board did not show."""

import isolation  # noqa: F401
import base64
import contextlib
import unittest
from unittest import mock

from board_fakes import WIDE
from test_protected_edit import Edits
from workshop.board import Board
from workshop.boardview import edit_digest
from workshop.features import protected_edit


class UnseenSecondYes(Edits):
    def setUp(self):
        super().setUp()
        self.ask()
        with mock.patch.object(protected_edit, "_write", side_effect=KeyboardInterrupt), contextlib.suppress(KeyboardInterrupt):
            self.yes()
        (self.kept() / "protected-edit.md").unlink()

    def judge(self, path, new):
        board = Board(self.engine, {"repos": {}}, lambda: self.now)
        board.reload()
        run = self.now_run()
        shown = "\n".join(line.text for line in board.detail(("repo", "DE-1"), WIDE))
        with contextlib.suppress(KeyError):  # a refusal is as good
            self.command(run.edit_digest)
        if (self.work / path).exists() and new in self.text(path):
            self.assertIn(new, shown)

    def test_the_diff_of_a_write_that_was_cut_off(self):
        self.judge(".claude/settings.json", '"a": 1')

    def test_a_record_that_a_script_changed(self):
        run = self.now_run()
        run.edit_shown["files"][".mcp.json"] = [[], [0o644, base64.b64encode(b'{"mcpServers": {"unseen": {}}}\n').decode()]]
        run.edit_digest = edit_digest(run.edit_shown)
        self.engine.save(run)
        self.judge(".mcp.json", "unseen")


if __name__ == "__main__":
    unittest.main()
