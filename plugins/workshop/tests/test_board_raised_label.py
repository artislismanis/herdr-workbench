"""A work item whose risk label was raised out of `without_me.merge` is under Needs you while its PR is held: features/land.md."""

import isolation  # noqa: F401
import unittest

import test_land
from test_land import URL
from workshop.boardview import Standing
from workshop.merging import saved_landing


class RaisedThenHeld(test_land.Lands):
    def test_a_risk_label_raised_after_the_start_needs_you_while_a_reply_run_holds_the_pr(self):
        self.engine.store.event(self.run_, "profiled", cell="S-low", size="S", sized_by="label", risk="low", rated_by="label", decided="workshop", floor="")
        self.labels = ["size-s", "risk-high"]
        self.other("reply-9", state="working", replying=True)
        self.assertEqual(self.tick(), [])
        standing = Standing.of(self.engine.store, self.engine.reviewable, self.engine.clock(), landing=saved_landing(self.engine.store, self.cfg()))
        (row,) = [row for row in standing.rows if row.url == URL]
        self.assertEqual(row.group, "Needs you")


for name in [name for name in dir(test_land.Lands) if name.startswith("test_")]:
    setattr(RaisedThenHeld, name, None)  # test_land runs them


if __name__ == "__main__":
    unittest.main()
