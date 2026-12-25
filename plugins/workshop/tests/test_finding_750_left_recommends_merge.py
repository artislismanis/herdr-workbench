"""The decision for a PR that the tick left recommends no merge, as its reason speaks against one."""

import isolation  # noqa: F401
import unittest

from board_acceptance_world import url
from test_board_needs_you_only import LANDS, Numbered
from workshop.engine_base import LANDING, VERDICTS


class LeftRecommendsMerge(Numbered):
    extra = LANDS

    def test_no_option_is_recommended(self):
        self.add("926", stands="finished", pr=url(926), quiet=0.1, opened=True)
        self.pr(926, move="others", mine=True, state="awaiting review")
        self.store.write(LANDING, {url(926): {"head": "", "ready": "head926"}})
        self.store.write(VERDICTS, {"at": self.now - 60, "prs": {url(926): {"kind": "leave", "why": "a second AI review of this commit asks for changes"}}})
        (one,) = [one for one in self.decisions() if one["ref"] == url(926)]
        self.assertIsNone(one["recommendation"]["option"])


if __name__ == "__main__":
    unittest.main()
