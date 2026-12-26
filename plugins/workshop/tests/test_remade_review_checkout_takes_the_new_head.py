"""A PR review whose checkout workshop makes again at new commits reads them, and isn't blamed for them."""

import isolation  # noqa: F401
import shutil
import unittest
from unittest import mock

import test_engine_reviews


class RemadeReviewCheckoutTakesTheNewHead(unittest.TestCase):
    URL, details = test_engine_reviews.Reviews.URL, test_engine_reviews.Reviews.details
    setUp, start, to_review = test_engine_reviews.Reviews.setUp, test_engine_reviews.Reviews.start, test_engine_reviews.Reviews.to_review

    def test_a_checkout_made_again_at_new_commits_does_not_stop_the_review(self):
        run = self.to_review(self.start())
        self.engine.posted(run)
        self.engine.leave(run)
        source = test_engine_reviews.PullRequestSource
        with mock.patch.object(source, "details", return_value=self.details):
            run = self.engine.start("r", "pr-7", self.root, "main", test_engine_reviews.load("review"), source(self.root), commands={"qa": "make test"}, pr=self.URL, restart=True)
            (self.engine.store.files(run) / "qa.exit").write_text("0\n")
            run = self.engine.advance(run)
            self.assertEqual((run.current["id"], run.stands, run.phase), ("ai-review", "working", "prompted"), run.reason)
            shutil.rmtree(self.tools.work)
            self.tools.heads = [run.read_head, "pushed-while-it-read"]
            self.tools.statuses[run.step_agent] = "gone"
            run = self.engine.advance(run)
        self.assertEqual(run.stands, "working", run.reason)


if __name__ == "__main__":
    unittest.main()
