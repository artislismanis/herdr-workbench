"""A diff that puts a folder where workshop's own copy goes is refused, or a yes to it leaves no part behind."""

import isolation  # noqa: F401
import unittest

from test_protected_edit import SETTINGS, Edits, added, diff, edit


class FolderInWay(Edits):
    def files(self):
        return {path.relative_to(self.work).as_posix(): path.read_text() for path in (self.work / ".claude").rglob("*") if path.is_file()}

    def test_a_yes_never_leaves_it_half_applied(self):
        inner, before = ".claude/.settings.json.workshop/b.md", self.files()
        run = self.ask(edit(added(inner, "one") + diff(SETTINGS, "{}", "[]"), inner, SETTINGS))
        if run.edit_digest:  # a refusal is as good
            self.yes()
        self.assertIn(self.files(), (before, {inner: "one\n", SETTINGS: "[]\n"}))
        self.assertFalse(self.now_run().edit_write)


if __name__ == "__main__":
    unittest.main()
