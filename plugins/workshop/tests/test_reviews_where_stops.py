import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_reviews_together import BLOCKS, INJECTS, PASS, Case, report  # noqa: E402


class WhereAtAStop(Case):
    def line(self, verdict):
        return next(one for one in (self.files / "where.md").read_text().splitlines() if one.startswith(f"- {verdict}:"))

    def test_security_at_its_cap_parks_though_ai_review_is_held(self):
        self.through("Done\n", PASS, INJECTS, "Done\n", INJECTS)
        self.tools.fixed = ["a.py"]
        self.through("Done\n", BLOCKS)
        self.assertEqual(self.at(), "security")
        said = self.line("CHANGES_NEEDED")
        self.finish(INJECTS)
        self.assertEqual((self.run.status, self.at()), ("parked", "security"))
        self.assertIn("parks the run", said)

    def test_ai_review_needs_you_parks_though_security_is_held(self):
        self.through("Done\n", PASS, INJECTS)
        self.tools.fixed = ["b.py"]
        self.through("Done\n", INJECTS, "Done\n", INJECTS)
        self.assertEqual(self.at(), "ai-review")
        said = self.line("NEEDS_YOU")
        self.finish(report("NEEDS_YOU", "### F1 needs you: A call"))
        self.assertEqual((self.run.status, self.at()), ("parked", "ai-review"))
        self.assertIn("parks the run", said)


if __name__ == "__main__":
    unittest.main()
