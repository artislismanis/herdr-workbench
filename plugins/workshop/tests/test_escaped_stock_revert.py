import isolation  # noqa: F401
import shutil
import unittest

import test_escaped


class StockRevert(unittest.TestCase):
    setUp, commit, log, ran = test_escaped.Escaped.setUp, test_escaped.Escaped.commit, test_escaped.Escaped.log, test_escaped.Escaped.ran
    event = staticmethod(test_escaped.Escaped.event)

    def test_a_revert_that_holds_only_stock_lines_gives_no_reason(self):
        sha = "0" * 40
        for name, message in (
            ("a squash of two reverts", f'Revert "count" (#10)\n\n* Revert "a"\n\nThis reverts commit {sha}.\n\n* Revert "b"\n\nThis reverts commit {sha}.'),
            ("the trailers of Claude Code", f'Revert "count"\n\nThis reverts commit {sha}.\n\n\U0001f916 Generated with [Claude Code](https://claude.com/claude-code)\n\nCo-Authored-By: Claude <noreply@anthropic.com>'),
        ):
            with self.subTest(name):
                shutil.rmtree(self.root / "held-drafts", ignore_errors=True)
                self.log(self.event("reverted", commit=self.commit(message)))
                code, said = self.ran(test_escaped.PR)
                self.assertEqual(code, 2, said)
                self.assertIn("gives no reason", said)
