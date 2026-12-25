import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_reconcile import CFG, Reconcile  # noqa: E402

from workshop import reconcile  # noqa: E402


class OriginalHeading(Reconcile):
    def test_either_heading_over_the_original_cuts_the_same_design(self):
        record = self.store.read("workstreams/repo--DE-1/record.json")
        for heading in ("Original work item", "Original ticket"):
            with self.subTest(heading=heading):
                self.tracker.bodies["DE-1"] = f"## Design\n\nThe design, as a person edited it.\n\n## {heading}\n\nAdd a table.\n\n## Design\n\nMine."
                said = reconcile.text_of(self.engine, CFG, "repo", "DE-1", record, "repo/DE-3", original=True)
                self.assertEqual(said, f"## {heading}\n\nAdd a table.\n\n## Design\n\nMine.")


def load_tests(loader, tests, pattern):  # only the new test, not every test of the class it reuses
    return unittest.TestSuite([OriginalHeading("test_either_heading_over_the_original_cuts_the_same_design")])


if __name__ == "__main__":
    unittest.main()
