import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_independent_review as reviews  # noqa: E402
from workshop.features import note  # noqa: E402
from workshop.without_me import review_hold  # noqa: E402
from fakes import Case  # noqa: E402


class DroppedReview(Case):
    draft, tick, reviews = reviews.Review.draft, reviews.Review.tick, reviews.Review.reviews

    def setUp(self):
        super().setUp()
        self.cfg = {"repos": {"repo": {"path": str(self.root)}}, "max_active": 5}
        self.replies, self.full = [], False

    def why(self):
        run = self.engine.store.load("repo", "DE-1")
        head = run.passed["ai-review"][1]
        return review_hold(self.engine, "repo", reviews.URL, "M-medium", head, head, run.pushed)

    def test_a_review_you_stop_and_drop_still_holds_the_merge(self):
        self.draft()
        self.tick()
        (review,) = self.reviews()
        note.note(self.engine, ["note", review.key, "Not now.", "--stop"])
        self.assertIn("independent review", self.why())
        (review,) = self.reviews()
        self.engine.drop(review)
        self.assertNotEqual(self.why(), "")


if __name__ == "__main__":
    unittest.main()
