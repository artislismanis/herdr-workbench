import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_reviews_together import INJECTS, PASS, Case  # noqa: E402


class Where(Case):
    def test_where_does_not_skip_a_reviewer_still_to_catch_up(self):
        self.through("Done\n", PASS, INJECTS)
        self.tools.fixed = ["b.py"]  # not a file `ai-review` reviewed
        self.finish()
        self.assertEqual(self.at(), "security")
        said = next(line for line in (self.files / "where.md").read_text().splitlines() if line.startswith("- PASS:"))
        self.finish(PASS)
        self.assertEqual(self.at(), "ai-review")
        self.assertIn("ai-review", said)


if __name__ == "__main__":
    unittest.main()
