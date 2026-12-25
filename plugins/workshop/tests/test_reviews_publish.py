import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_reviews_together import PASS, Case  # noqa: E402


class Publish(Case):
    def test_a_reviewer_set_to_publish_on_the_work_item_still_posts_its_report(self):
        next(s for s in self.run.pipeline["steps"] if s["id"] == "security")["publish"] = "ticket"
        self.through("Done\n", PASS, PASS)
        self.assertEqual(self.at(), "qa")
        self.assertTrue([said for said in self.source.reports if "## Findings" in said], self.source.reports)


if __name__ == "__main__":
    unittest.main()
