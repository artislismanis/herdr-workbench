"""A new file a read-only step left, with a name git puts in quotes, never goes on with the run once its finding's test stopped."""

import isolation  # noqa: F401
import unittest

import test_pre_existing_tests as base


class LeftByTheReviewer(base.Old):
    def left(self, name):
        self.start()
        (self.work / name).write_text("left by the reviewer\n", encoding="utf-8")
        self.raised()
        self.run_.command_pid = 0
        self.ran("")  # the test ends with no exit code
        self.assertEqual(self.run_.stands, "stop", self.run_.reason)
        self.run_ = self.engine.retry(self.run_, "", person=False, who="The Operator")
        if self.run_.stands == "working":  # a new agent started, so let it end cleanly
            self.review()
        went_on = self.run_.stands == "working" and (self.work / name).exists()
        self.assertFalse(went_on, f"{name} went on to {self.run_.current['id']}")

    def test_a_file_with_an_accent_does_not_go_on(self):
        self.left("café.py")

    def test_a_file_with_a_space_does_not_go_on(self):
        self.left("my notes.py")


if __name__ == "__main__":
    unittest.main()
