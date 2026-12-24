import isolation  # noqa: F401
import subprocess
import unittest
from unittest import mock

from test_learn import DAY, NOW, Gathering, log

from workshop.outcomes import fixes, reverts
from workshop.tools import Tools

PRS = {n: f"https://github.com/o/r/pull/{n}" for n in (21, 22, 30)}
TITLE = 'Revert "Add count (#21)"'
BODY = "Reverts o/r#21\n\nIt has failed since #22."


class OneRevertPr(unittest.TestCase):
    setUp, gather, linked, followed = Gathering.setUp, Gathering.gather, Gathering.linked, Gathering.followed

    def git(self, *args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@x", "-c", "commit.gpgsign=false", *args], cwd=self.root, check=True, capture_output=True, text=True).stdout.strip()

    def test_a_revert_pr_that_mentions_a_second_pr_is_one_fault(self):
        self.git("init", "-q")
        self.git("commit", "-qm", "base", "--allow-empty")
        (self.root / "a.py").write_text("1\n")
        self.git("add", "a.py")
        message = f"{TITLE} (#30)\n\n{BODY}"
        self.git("commit", "-qm", message)
        commit = self.git("rev-parse", "HEAD")
        # What the look at merged PRs logs for this one revert.
        timeline = [{"event": "cross-referenced", "source": {"issue": {"title": TITLE, "body": BODY, "pull_request": {"html_url": PRS[30], "merged_at": "2026-01-02T00:00:00Z"}}}}]
        self.assertEqual([found for found, _ in reverts([(commit, 2.0, message)], "o/r", "21", "", 1.0)], [commit])
        self.assertEqual(fixes(timeline, "o/r", "22", "", 1767225600.0, []), [PRS[30]])
        log(self.store, "11", "reverted", NOW - DAY, pr=PRS[21], commit=commit)
        log(self.store, "12", "followed_up", NOW - DAY, pr=PRS[22], fix=PRS[30])
        self.read = Tools().escape
        seen = {"title": TITLE, "body": BODY, "files": [{"path": "a.py"}], "number": 30, "url": PRS[30], "mergeCommit": {"oid": commit}}
        pulls = [{"number": 30, "merged_at": "2026-01-02T00:00:00Z"}]
        with mock.patch("workshop.tools.run_json", side_effect=lambda *argv, **kwargs: pulls if argv[1] == "api" else seen):
            self.gather()
        self.assertEqual(self.corrections, {})


if __name__ == "__main__":
    unittest.main()
