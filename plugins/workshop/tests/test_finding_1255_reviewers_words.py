"""A line of a finding that starts with a word such as "Workshop has" is the reviewer's, not workshop's own."""

import isolation  # noqa: F401
import unittest

import test_pre_existing_tests as base

SAID = "Workshop has no check of the last row at a.py:2, so the export drops it."


class ReviewersWords(base.Old):
    def test_git_blame_still_reads_the_place_in_it(self):
        self.start().review(base.finding("", body=f"{SAID}\n\nBreaks: none"))
        self.assertEqual((self.kind(), self.by()), ("blocking", [{"touched": ["F1"]}]))

    def test_the_work_item_still_holds_it(self):
        self.start().raised(base.finding(body=f"{SAID}\n\nBreaks: none\nTest: {base.TEST}\nFiles: {base.PATH}"))
        self.both()
        (work_item,) = self.held()
        self.assertIn(SAID, work_item.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
