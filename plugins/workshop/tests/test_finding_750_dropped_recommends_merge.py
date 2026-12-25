"""The decision for a PR with a dropped go recommends no merge, as its reason speaks against one."""

import isolation  # noqa: F401
import unittest

from board_acceptance_world import url
from test_board_needs_you_only import LANDS, Numbered
from workshop.engine_base import DROPPED


class DroppedRecommendsMerge(Numbered):
    extra = LANDS

    def test_no_option_is_recommended(self):
        self.add("926", stands="finished", pr=url(926), quiet=0.1, opened=True)
        self.pr(926, move="others", mine=True, state="awaiting review")
        self.store.write(DROPPED, {url(926): {"why": "The tick marked it ready and now leaves it: its second check says not safe."}})
        (one,) = [one for one in self.decisions() if one["ref"] == url(926)]
        self.assertEqual(one["recommendation"], {"option": None, "why": ""})
        self.assertEqual(len(one["options"]), 1, "you can still give the go")


if __name__ == "__main__":
    unittest.main()
