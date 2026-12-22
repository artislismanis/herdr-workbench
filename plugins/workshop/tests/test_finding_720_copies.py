import isolation  # noqa: F401
import unittest

from test_finding_720_rounds import drawn, under


class Copies(unittest.TestCase):
    def test_the_reviewers_copies_sit_with_the_review(self):
        lines = drawn([("departures.md", 195), ("disputed.md", 195)])
        self.assertEqual("ai-review", under(lines, "departures.md"))
        self.assertEqual("ai-review", under(lines, "disputed.md"))
