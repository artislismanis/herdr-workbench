import isolation  # noqa: F401

import unittest

import test_finding_1268_edit_in_a_copy_skipped as copies
from test_engine_dropping import git


class TitleInWordsOfGit(copies.EditInACopySkipped):
    """The log of `git pull --rebase` ends in the title of their commit, which can read like a merge made here."""

    def drop_log_entries_of(self, commit):
        for log in [path for path in (self.repo / ".git").rglob("*") if path.is_file() and "logs" in path.parts]:
            kept = [line for line in log.read_bytes().splitlines(keepends=True) if line.split()[1].decode() != commit]
            log.write_bytes(b"".join(kept))

    def test_their_work_under_a_title_that_reads_like_a_merge_stays_on_origin(self):
        self.commit(self.other, "their-edit")
        git(self.other, "commit", "-q", "--amend", "-m", "x: Merge made by hand", "--date", "2026-01-02T03:04:05")  # theirs is older than the copy
        self.take_theirs()
        theirs = self.tip()
        self.below_moves()
        git(self.work, "pull", "-q", "--rebase", "origin", "workshop/de-0")
        self.assertRegex(git(self.work, "reflog", "--format=%gs"), r"(?m)^pull .*\(pick\): x: Merge made by hand$")
        self.below_head = git(self.repo, "rev-parse", "workshop/de-0")
        run = self.run_on_top("working")
        self.engine._push(run, self.work)
        was = self.tip()
        self.assertNotEqual(was, theirs)
        self.assertIn("their-edit", self.on_origin())
        self.drop_log_entries_of(theirs)
        self.restack_again(run, "their-edit", lambda: git(self.work, "rebase", "--skip"))
        self.assert_stopped(run, was)


for name in dir(copies.EditInACopySkipped):
    if name.startswith("test_"):
        setattr(TitleInWordsOfGit, name, None)


if __name__ == "__main__":
    unittest.main()
