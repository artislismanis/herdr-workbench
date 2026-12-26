"""A review stopped in the run of a finding's test leaves the worktree to a person, but still answers for a commit."""

import isolation  # noqa: F401
import unittest

import test_pre_existing_tests as base


class Stopped(base.Old):
    def no_code(self):
        """The test run ends with no exit code, once workshop has looked at what the reviewer left."""
        self.run_.command_pid = 0
        self.ran("")
        self.assertEqual(self.run_.stands, "stop")
        self.assertIn("without a readable exit code", self.run_.reason)

    def by_the_operator(self):
        self.run_ = self.engine.retry(self.run_, "", person=False, who="The Operator")

    def test_a_retry_by_the_operator_keeps_a_file_a_person_added(self):
        self.start().raised()
        self.no_code()
        (self.work / "mine.txt").write_text("a person's work\n", encoding="utf-8")
        self.by_the_operator()
        self.assertEqual((self.run_.stands, self.run_.current["id"]), ("working", "ai-review"), self.run_.reason)
        self.assertTrue((self.work / "mine.txt").exists())

    def test_a_commit_made_during_the_test_still_stops_the_retry(self):
        self.start().raised()
        self.git("commit", "-q", "--allow-empty", "-m", "by the test")
        self.no_code()
        self.by_the_operator()
        self.assertEqual((self.run_.stands, self.run_.reason), ("stop", "ai-review is read-only but changed files."))


if __name__ == "__main__":
    unittest.main()
