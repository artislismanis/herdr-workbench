"""A CI fix that ends the review of a reply push gets no review of its own head."""

import isolation  # noqa: F401
import unittest

import test_reply_landing as landing
from test_land import URL


class CiHead(landing.Replied):
    def test_the_head_of_a_ci_fix_stays_with_the_person(self):
        self.change(wants_review=True)
        landing.review_tick(self)
        self.report(landing.CLEAN)
        self.push_by_reply()
        landing.review_tick(self)
        fixer = self.other("ci-9", stands="working", fixing=True, wants_review=False)
        self.engine._end_review("repo", URL)
        self.at_head("c3")
        self.engine.store.note("repo", "ci-9", "pushed", issue="ci", commit="c3", undo=[])
        fixer.stands, fixer.landed = "finished", "green"
        self.engine.save(fixer)
        landing.review_tick(self)
        if any(review.stands == "working" for review in landing.independent(self)):
            self.report(landing.CLEAN)
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.started(), 2)


if __name__ == "__main__":
    unittest.main()
