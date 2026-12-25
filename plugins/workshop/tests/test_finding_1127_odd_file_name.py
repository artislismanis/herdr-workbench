import isolation  # noqa: F401
import contextlib
import io
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_leftovers as base  # noqa: E402
from test_engine_dropping import git  # noqa: E402
from cli_patch import cli_patch  # noqa: E402
from workshop.features.status import show_status  # noqa: E402


class OddFileName(base.World):
    """A file name that isn't UTF-8 goes into a kept line, and `workshop status` still prints it on a UTF-8 terminal."""

    def test_status_prints_the_kept_line_of_a_file_name_that_is_not_utf8(self):
        git(self.work, "update-index", "--add", "--cacheinfo", f"160000,{git(self.work, 'rev-parse', 'HEAD')},sub")
        git(self.work, "commit", "-q", "-m", "sub")
        copy = base.TestCopies.copy(self, "workshop/7")
        base.TestCopies.session(self, copy)
        self.stopped(stands="finished", landed="merged", merged_by="ann", worktree="")
        (copy / "sub").mkdir(exist_ok=True)
        (copy / "sub" / os.fsdecode(b"caf\xe9")).write_text("mine")
        self.look()
        self.assertTrue(copy.is_dir())
        self.assertIn(f"kept     {copy} ", self.status())

    def test_status_prints_why_a_worktree_stays_for_a_submodule_folder_that_is_not_utf8(self):
        name = os.fsdecode(b"caf\xe9")
        git(self.work, "update-index", "--add", "--cacheinfo", f"160000,{git(self.work, 'rev-parse', 'HEAD')},{name}")
        git(self.work, "commit", "-q", "-m", "sub")
        (self.work / name).mkdir()
        git(self.work / name, "init", "-q")
        self.stopped(repo_path=str(self.repo))
        self.look()
        self.assertTrue(self.work.is_dir())
        self.assertIn(f"kept     r/7 {self.work}: it has a submodule repo of its own, which would go with it, in {self.work}/caf\\udce9/.git\n", self.status())

    def status(self):
        """What `workshop status` prints on a UTF-8 terminal."""
        raw = io.BytesIO()
        terminal = io.TextIOWrapper(raw, encoding="utf-8", errors="strict")
        with cli_patch("your_pile", return_value=""), contextlib.redirect_stdout(terminal):
            show_status(self.engine, self.cfg)
            terminal.flush()
        return raw.getvalue().decode("utf-8")


if __name__ == "__main__":
    unittest.main()
