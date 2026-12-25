"""A PR that has merged asks for no merge, however you once cancelled one."""

import isolation  # noqa: F401
import unittest

from board_acceptance_world import OPERATE, url
from test_board_needs_you_only import LANDS, Numbered
from workshop.engine_base import CANCELLED


class LeftAfterMerge(Numbered):
    extra = LANDS

    def test_a_merged_pr_that_waits_for_prod_asks_for_no_merge(self):
        self.add("926", stands="finished", pr=url(926), quiet=0.1, opened=True, deployed="preprod", merged_by="you")
        self.store.write(CANCELLED, {url(926): "it waits for a new go from you, as you cancelled its merge"})
        self.assertEqual([one["ask"] for one in self.decisions() if one["ref"] == url(926)], [])
        self.assertEqual(self.section(self.listing(self.look(), OPERATE), "Needs you"), [])


if __name__ == "__main__":
    unittest.main()
