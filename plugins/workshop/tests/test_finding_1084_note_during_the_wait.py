"""A note on a run held by GitHub's limit keeps the reason for the hold: features/github_limit.md."""

import isolation  # noqa: F401
import unittest
from unittest import mock

from test_note import NEW, Noted
from workshop.shell import Limited


class NoteDuringTheWait(Noted):
    def test_a_changed_done_line_leaves_the_hold_said(self):
        run = self.to_implement()
        run = self.engine._send_back(run, "", "acceptance-tests", stopped=True, go=False)
        run.phase = ""
        limit = Limited("used up")
        limit.until = self.now + 600
        self.engine._wait_for_github(run, limit)
        self.engine.save(run)
        with mock.patch("workshop.engine.github_held", return_value=True):
            run = self.leave("--done-line", "1", NEW)
        self.assertEqual((run.status, run.current["id"]), ("running", "acceptance-tests"))
        self.assertTrue(not run.github_until or run.held.startswith("GitHub's hourly limit"), f"held until {run.github_until}, but says {run.held!r}")


if __name__ == "__main__":
    unittest.main()
