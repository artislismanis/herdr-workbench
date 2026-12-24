"""A failed read still counts where another merge in the repo goes first on the tick between: features/land.md."""

import isolation  # noqa: F401
from unittest import mock

import test_land
from test_land import RUNNING, TOP, URL
from workshop.engine_base import MERGING, VERDICTS
from workshop.shell import ToolError


class FailedReadAroundAQueuedTick(test_land.Lands):
    def kind(self):
        self.tick()
        return self.engine.store.read(VERDICTS)["prs"][URL]["kind"]

    def unreadable(self):
        def fails(url):
            raise ToolError("gh api failed: HTTP 404")

        return mock.patch.object(self.tools, "open_stack", fails)

    def test_the_second_failed_read_moves_it_to_needs_you(self):
        self.tip = RUNNING
        with self.unreadable():
            self.assertEqual(self.kind(), "wait")
        self.engine.store.write(MERGING, {TOP: {}})
        self.tick()
        self.engine.store.write(MERGING, {})
        with self.unreadable():
            self.assertEqual(self.kind(), "leave")


for name in [name for name in dir(test_land.Lands) if name.startswith("test_")]:
    if name not in vars(FailedReadAroundAQueuedTick):
        setattr(FailedReadAroundAQueuedTick, name, None)  # its tests run in test_land.py
