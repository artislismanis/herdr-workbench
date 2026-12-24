import isolation  # noqa: F401
import subprocess
import unittest
from unittest import mock

from test_learn import DAY, NOW, Gathering, log

from workshop.outcomes import fixes, reverts
from workshop.tools import Tools

PRS = {n: f"https://github.com/o/r/pull/{n}" for n in (9, 22, 30)}
BODY = "It has failed since #22."


class CopiedRevert(unittest.TestCase):
    setUp, gather, linked, followed = Gathering.setUp, Gathering.gather, Gathering.linked, Gathering.followed

    def git(self, *args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@x", "-c", "commit.gpgsign=false", *args], cwd=self.root, check=True, capture_output=True, text=True).stdout.strip()

    def test_a_revert_pr_that_holds_a_copy_of_another_revert_pr_is_one_fault(self):
        self.git("init", "-q", "-b", "main")
        self.git("commit", "-qm", "base", "--allow-empty")
        self.git("switch", "-qc", "port")
        (self.root / "a.py").write_text("1\n")
        self.git("add", "a.py")
        # The squash of revert PR 10 on another branch, cherry-picked into PR 30.
        message = 'Revert "Add count (#9)" (#10)'
        self.git("commit", "-qm", message)
        commit = self.git("rev-parse", "HEAD")
        self.git("switch", "-q", "main")
        self.git("merge", "-q", "--no-ff", "port", "-m", "Merge pull request #30 from o/port")
        title = "Revert the count here too"
        timeline = [{"event": "cross-referenced", "source": {"issue": {"title": title, "body": BODY, "pull_request": {"html_url": PRS[30], "merged_at": "2026-01-02T00:00:00Z"}}}}]
        self.assertEqual([found for found, _ in reverts([(commit, 2.0, message)], "o/r", "9", "0" * 40, 1.0)], [commit])
        self.assertEqual(fixes(timeline, "o/r", "22", "", 1767225600.0, []), [PRS[30]])
        log(self.store, "11", "reverted", NOW - DAY, pr=PRS[9], commit=commit)
        log(self.store, "12", "followed_up", NOW - DAY, pr=PRS[22], fix=PRS[30])
        self.read = Tools().escape

        def answered(*argv, **kwargs):
            if argv[1] == "api":
                return [{"number": 30, "merged_at": "2026-01-02T00:00:00Z"}]
            return {"title": title, "body": BODY, "files": [{"path": "a.py"}]}

        with mock.patch("workshop.tools.run_json", side_effect=answered):
            self.gather()
        self.assertEqual(self.corrections, {})


if __name__ == "__main__":
    unittest.main()
