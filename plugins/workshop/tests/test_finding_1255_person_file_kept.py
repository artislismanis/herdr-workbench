"""A file a person adds after workshop failed to put the files back is still there once the run goes on."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_pre_existing_tests as base


class PersonsFile(base.Old):
    def test_a_retry_keeps_a_file_added_while_the_run_was_stopped(self):
        self.start().raised()
        with mock.patch.object(self.tools, "lay_tree", side_effect=base.ToolError("disk full")):
            self.ran(1)
        self.assertEqual((self.run_.status, self.run_.proof_laid), ("parked", True))
        self.assertIn("puts the change's files back", self.run_.reason)  # it sends the person to this folder
        (self.work / "mine.txt").write_text("a person's work\n", encoding="utf-8")
        self.run_ = self.engine.resume(self.run_)
        self.assertEqual((self.run_.status, self.run_.proof_laid), ("running", False))
        self.assertTrue((self.work / "mine.txt").exists())


if __name__ == "__main__":
    unittest.main()
