import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case  # noqa: E402
from workshop.engine_base import shared  # noqa: E402


class FilesLineWithAMark(Case):
    def files(self, line):
        run = self.start()
        (self.kept() / "tasks.md").write_text(f"{line}\nVERDICT: READY\n", encoding="utf-8")
        self.engine._note_plan(run, run.pipeline["steps"][run.index_of("tasks")])
        self.engine.store.path("repo", "DE-1").unlink()
        return run.files_planned

    def test_a_confidence_mark_is_never_taken_for_a_file_two_work_items_share(self):
        ours = self.files("FILES: src/a.py (high confidence)")
        theirs = self.files("FILES: src/b.py (high confidence)")
        self.assertEqual(shared(ours, theirs), "", f"{ours} and {theirs}")


if __name__ == "__main__":
    unittest.main()
