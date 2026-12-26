"""What a read-only step left and workshop could not put back never goes on with the run by a retry of the Operator."""

import isolation  # noqa: F401
import unittest

import test_pre_existing_tests as base
from workshop import lead


class NotPutBack(base.Old):
    def left(self, name):
        self.start()
        (self.work / name).write_text("one\n", encoding="utf-8")
        self.git("add", "--", name)
        (self.work / name).write_text("two\n", encoding="utf-8")
        self.review()
        self.operator_goes_on(name)

    def operator_goes_on(self, name):
        if lead.stopped(self.run_):  # the Operator may look at this stop, and retry it
            self.run_ = self.engine.retry(self.run_, "", person=False, who="The Operator")
            self.review()
        went_on = self.run_.stands == "working" and (self.work / name).exists()
        self.assertFalse(went_on, f"{name} went on to {self.run_.current['id']}")

    def test_a_plain_name_does_not_go_on(self):
        self.left("notes.py")

    def test_a_name_with_a_space_does_not_go_on(self):
        self.left("my notes.py")

    def test_a_repo_does_not_go_on_once_the_test_of_a_finding_stopped(self):
        self.start()
        self.git("init", "-q", "a_repo")
        self.git("-C", "a_repo", "commit", "-q", "--allow-empty", "-m", "x")
        self.raised()
        if self.run_.phase.startswith("proof-"):
            self.run_.command_pid = 0
            self.ran("")  # the test ends with no exit code
        self.operator_goes_on("a_repo")


if __name__ == "__main__":
    unittest.main()
