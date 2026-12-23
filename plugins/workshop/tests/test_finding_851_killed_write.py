"""Workshop never says that no file changed while a killed write has left a file of its own in the worktree."""

import isolation  # noqa: F401
import os
import unittest
from pathlib import Path
from unittest import mock

from test_protected_edit import Edits, added, edit


class KilledWrite(Edits):
    def files(self):
        return sorted(path.relative_to(self.work).as_posix() for path in (self.work / ".claude").rglob("*"))

    def test_a_note_after_a_kill_leaves_no_stray_file_unsaid(self):
        digest = self.ask(edit(added(".claude/a.md", "one"), ".claude/a.md")).edit_digest
        before, real = self.files(), os.replace

        def killed(source, target, **kwargs):
            if self.work in Path(target).parents:
                os._exit(9)  # as a kill does, with no clean-up
            return real(source, target, **kwargs)

        child = os.fork()
        if not child:
            try:
                with mock.patch("os.replace", killed):
                    self.command(digest)
            finally:
                os._exit(1)
        self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]), 9)
        self.engine.answer(self.now_run(), "No")
        if "no file changed" in self.now_run().edit_told:
            self.assertEqual(self.files(), before)


if __name__ == "__main__":
    unittest.main()
