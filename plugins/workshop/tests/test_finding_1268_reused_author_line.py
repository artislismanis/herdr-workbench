import isolation  # noqa: F401

import subprocess
import unittest

import test_finding_1268_edit_in_a_copy_skipped as copies
from test_engine_dropping import git


class ReusedAuthorLine(copies.EditInACopySkipped):
    """A copy made with `git commit -C` logs as a plain commit, and keeps their author line."""

    def test_their_work_committed_with_their_author_line_stays_on_origin(self):
        self.commit(self.other, "their-edit")
        git(self.other, "commit", "-q", "--amend", "--no-edit", "--date", "2026-01-02T03:04:05")  # theirs is older than the copy
        self.take_theirs()
        theirs = self.tip()
        git(self.work, "reset", "-q", "--hard", self.pushed)
        git(self.work, "cherry-pick", "-n", theirs)
        git(self.work, "commit", "-q", "-C", theirs)
        run = self.run_on_top("working")
        self.engine._push(run, self.work)
        self.assertIn("their-edit", self.on_origin())
        # What git leaves 30 days on: their commit left the branch, so its entries go.
        for log in [path for path in (self.repo / ".git").rglob("*") if path.is_file() and "logs" in path.parts]:
            kept = [line for line in log.read_bytes().splitlines(keepends=True) if line.split()[1].decode() != theirs]
            log.write_bytes(b"".join(kept))
        was = self.tip()

        def skip_their_commit():
            subprocess.run(["git", "rebase", "--skip"], cwd=self.work, capture_output=True, check=True)

        self.restack_again(run, "their-edit", skip_their_commit)
        self.assert_stopped(run, was)


for name in dir(copies.EditInACopySkipped):
    if name.startswith("test_") and name not in vars(ReusedAuthorLine):
        setattr(ReusedAuthorLine, name, None)


if __name__ == "__main__":
    unittest.main()
