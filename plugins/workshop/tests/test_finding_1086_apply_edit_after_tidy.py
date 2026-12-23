"""A yes to a diff still applies it after the hourly look took the worktree of the run."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_leftovers as leftovers_tests  # noqa: E402
from test_engine_dropping import git  # noqa: E402
from workshop.boardview import edit_digest  # noqa: E402
from workshop.features import protected_edit  # noqa: E402

SETTINGS = ".claude/settings.json"
CHANGE = f"- `{SETTINGS}`: the step needs it\n\n--- a/{SETTINGS}\n+++ b/{SETTINGS}\n@@ -1 +1 @@\n-{{}}\n+{{\"a\": 1}}\n"
NEW = "- `.claude/new.md`: the step needs it\n\ndiff --git a/.claude/new.md b/.claude/new.md\nnew file mode 100644\n--- /dev/null\n+++ b/.claude/new.md\n@@ -0,0 +1 @@\n+one\n"


class YesAfterTheLook(leftovers_tests.ClosedTickets):
    locals().update(dict.fromkeys((name for name in dir(leftovers_tests.ClosedTickets) if name.startswith("test_"))))  # its tests run in their own file

    def yes_after_the_look(self, diff, path, want):
        (self.work / ".claude").mkdir()
        (self.work / SETTINGS).write_text("{}\n")
        git(self.work, "add", "-f", SETTINGS)
        git(self.work, "commit", "-q", "-m", "settings")
        record = protected_edit._record(self.engine, None, protected_edit.check(self.work, diff.encode()))
        run = self.cleared_at("implement", status="waiting", edit_shown=record, edit_digest=edit_digest(record))
        self.engine.store.files(run).mkdir(parents=True, exist_ok=True)
        (self.engine.store.files(run) / "protected-edit.md").write_text(diff)
        self.source.is_closed, self.engine.person = False, True
        said = protected_edit.apply(self.engine, run, run.edit_digest)
        self.assertEqual((said, (self.work / path).read_text()), ("", want))

    def test_a_change_to_a_file_is_applied(self):
        self.yes_after_the_look(CHANGE, SETTINGS, '{"a": 1}\n')

    def test_a_new_file_is_applied(self):
        self.yes_after_the_look(NEW, ".claude/new.md", "one\n")


if __name__ == "__main__":
    unittest.main()
