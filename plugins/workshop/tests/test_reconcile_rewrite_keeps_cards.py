import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_reconcile import DEVIATION, Reconcile  # noqa: E402

from workshop import reconcile  # noqa: E402


class RewriteKeepsCards(Reconcile):
    """A brief rewrite after an `interface` entry must never cost the paid look its cards: the look is marked looked before it, so it's never asked again."""

    def test_a_failed_save_of_a_rewritten_run_keeps_the_looks_cards(self):
        self.run_of("DE-2")  # open, above DE-1, and its tracker body quotes OLD
        self.merge()
        real = self.engine.save
        self.engine.save = lambda run: (_ for _ in ()).throw(OSError("disk full")) if run.key == "DE-2" else real(run)
        try:
            self.look(DEVIATION)
        except OSError:
            pass
        finally:
            self.engine.save = real
        self.assertEqual(len(reconcile.read_state(self.engine).get("looked", [])), 1)
        self.assertEqual([c["sibling"] for c in self.cards()], ["repo/DE-2"])


def load_tests(loader, tests, pattern):  # only the new test, not every test of the class it reuses
    return unittest.TestSuite([RewriteKeepsCards("test_a_failed_save_of_a_rewritten_run_keeps_the_looks_cards")])


if __name__ == "__main__":
    unittest.main()
