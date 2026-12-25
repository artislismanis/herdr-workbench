"""Files that can't go back after a cut-off hold up their own run, never the whole tick, and an ordinary diff never gets there."""

import isolation  # noqa: F401
import contextlib
import subprocess
import unittest
from unittest import mock

from test_protected_edit import SETTINGS, Edits, added, diff, edit
from workshop.sources import Comment
from workshop.tick import check_work_items


class StuckFiles(Edits):
    def cut_off(self, text, written):
        """Workshop is stopped at the first thing it does once the files are written, however it writes them."""
        digest = self.ask(text).edit_digest

        def stopped(real):
            def call(*args, **kwargs):
                if written():
                    raise KeyboardInterrupt
                return real(*args, **kwargs)

            return call

        with contextlib.ExitStack() as patches:
            for holder, name in ((self.engine, "_untrusted_hooks"), (self.engine.store, "save"), (self.engine.store, "event"), (subprocess, "run")):
                patches.enter_context(mock.patch.object(holder, name, stopped(getattr(holder, name))))
            with self.assertRaises(KeyboardInterrupt):
                self.command(digest)
        return digest

    def test_a_comment_on_the_run_never_stops_the_tick(self):
        self.cut_off(edit(diff(SETTINGS, "{}", "[]"), SETTINGS), lambda: self.text() == "[]\n")
        outside = self.root / "outside"
        (self.work / ".claude").rename(outside)
        (self.work / ".claude").symlink_to(outside)
        self.source.said = [Comment(self.now_run().blocked_at + 1, True, "me", "No thanks")]
        for _ in range(3):
            check_work_items(self.engine)
        self.assertLessEqual(len(self.events("guided")), 1)

    def test_a_file_that_became_a_folder_goes_back(self):
        self.put(".claude/a", "x\n")
        gone = "diff --git a/.claude/a b/.claude/a\ndeleted file mode 100644\n--- a/.claude/a\n+++ /dev/null\n@@ -1 +0,0 @@\n-x\n"
        digest = self.cut_off(edit(gone + added(".claude/a/b.md", "y"), ".claude/a", ".claude/a/b.md"), (self.work / ".claude/a/b.md").is_file)
        self.assertEqual(self.command(digest)[0], 0)
        self.assertEqual(self.text(".claude/a/b.md"), "y\n")


if __name__ == "__main__":
    unittest.main()
