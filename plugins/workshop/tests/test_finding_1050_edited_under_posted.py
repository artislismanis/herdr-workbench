"""A base run that changes a hidden test's path stops, and that reason is posted on the ticket."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_engine_proof import TEST, built  # noqa: E402
from test_engine_proof_hidden import Hidden  # noqa: E402


class EditedUnder(Hidden):
    def stopped(self, dead=()):
        run = self.build(self.to_implement(bug="yes"), built(regression=TEST))
        self.tools.edited_under, self.tools.dead = [("tests/test_lock.py", "1a2b3c")], list(dead)
        return self.engine.advance(run) if dead else self.ran(run, "base", 1)

    def assert_withheld(self, run):
        self.assertEqual(run.status, "parked")
        self.assertNotIn("test_lock", "\n".join([run.reason, *self.source.reports]))
        self.assertIn("tests/test_lock.py (blob 1a2b3c)", self.file("hidden-tests/stop-reason.md"))

    def test_an_edited_path_is_not_named_on_the_ticket(self):
        self.assert_withheld(self.stopped())

    def test_nor_where_the_run_left_no_exit_code(self):
        self.assert_withheld(self.stopped(dead=[4242]))


if __name__ == "__main__":
    unittest.main()
