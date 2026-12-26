"""A read-only step still answers for a commit its finding's test made, where the record of that test can't be read."""

import isolation  # noqa: F401
import unittest

import test_pre_existing_tests as base
from workshop import lead


class BrokenRecord(base.Old):
    def test_a_commit_in_the_test_of_a_finding_stops_the_run(self):
        self.start().raised()
        self.git("commit", "-q", "--allow-empty", "-m", "its own")
        (self.folder / "checked.json").write_text("broken", encoding="utf-8")
        self.ran(1)
        self.assertEqual(self.run_.stands, "stop", self.run_.reason)
        if lead.stopped(self.run_):  # the Operator retries where it may, and the new agent ends cleanly
            self.run_ = self.engine.retry(self.run_, "", person=False, who="The Operator")
            if self.run_.phase == "prompted":
                self.review()
        self.assertEqual((self.run_.current["id"], self.run_.stands), ("ai-review", "stop"), self.run_.reason)


if __name__ == "__main__":
    unittest.main()
