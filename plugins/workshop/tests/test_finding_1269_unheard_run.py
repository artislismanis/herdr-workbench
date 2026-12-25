"""A run that takes up your waiting merge hears how it ends, also where GitHub fails a read: docs/how-to/deploy.md."""

import isolation  # noqa: F401
import unittest
from unittest import mock

from workshop.shell import Offline
from test_merge_wait import URL, Waits


class UnheardRun(Waits):
    def test_a_read_that_fails_as_the_run_takes_up_the_merge_still_answers_it(self):
        self.go()
        with mock.patch.object(self.tools, "checks", side_effect=Offline("GitHub didn't answer")):
            self.lister()
        self.background()
        self.assertEqual(self.merged, ["a1"])
        self.engine.answer.assert_called_once()
        self.assertIn(f"Approved and merged: {URL}", self.engine.answer.call_args.args[1])


if __name__ == "__main__":
    unittest.main()
