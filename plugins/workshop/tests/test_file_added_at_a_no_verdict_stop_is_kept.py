"""A file a person adds at a stop for a report with no verdict is still there after the Operator's retry."""

import isolation  # noqa: F401
import unittest

import test_pre_existing_tests as base


class AddedAtTheStop(base.Old):
    def test_a_retry_by_the_operator_keeps_a_file_a_person_added(self):
        self.start()
        for _ in range(4):  # the ask for the line, then whatever a rule tries, until the run stops
            if self.run_.stands != "working":
                break
            self.turn("## Findings\n\nNo verdict line.\n")
        self.assertEqual((self.run_.stands, self.run_.current["id"]), ("stop", "ai-review"), self.run_.reason)
        (self.work / "mine.txt").write_text("a person's work\n", encoding="utf-8")
        self.run_ = self.engine.retry(self.run_, "", person=False, who="The Operator")
        self.assertTrue((self.work / "mine.txt").exists(), f"mine.txt was deleted: {self.run_.stands} {self.run_.reason}")


if __name__ == "__main__":
    unittest.main()
