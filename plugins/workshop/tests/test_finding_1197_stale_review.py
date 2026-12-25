"""A review left stopped at an older head doesn't block the review of a newer reply push."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_reply_landing as landing
from test_land import URL
from workshop.shell import ToolError


class StaleReview(landing.Replied):
    def stop_the_review(self):
        for _ in range(6):
            (review,) = landing.independent(self)
            if review.status != "running":
                return
            self.report("nothing useful")
        self.fail("the review never stopped")

    def next_reply_gets_reviewed_and_merged(self, head):
        before = self.started()
        self.engine._end_review("repo", URL)  # as the start of a reply run does
        self.push_by_reply(head)
        landing.review_tick(self)
        self.assertEqual(self.started(), before + 1)
        self.report(landing.CLEAN)
        self.assertEqual(self.tick(), [(URL, head)])

    def test_after_a_review_with_no_verdict(self):
        self.push_by_reply()
        landing.review_tick(self)
        self.stop_the_review()
        self.next_reply_gets_reviewed_and_merged("b3")

    def test_after_the_first_review_of_the_cell_gave_no_verdict(self):
        self.change(wants_review=True)
        landing.review_tick(self)
        self.stop_the_review()
        self.next_reply_gets_reviewed_and_merged("b2")

    def test_after_a_review_failed_to_start_over_an_offer(self):
        self.push_by_reply()
        landing.review_tick(self)
        self.report(landing.CLEAN)
        self.push_by_reply("b3")
        with mock.patch.object(self.engine, "start", side_effect=ToolError("no")):
            landing.review_tick(self)
        self.next_reply_gets_reviewed_and_merged("b4")


if __name__ == "__main__":
    unittest.main()
