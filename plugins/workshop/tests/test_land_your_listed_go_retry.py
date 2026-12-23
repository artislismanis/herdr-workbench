"""Your merge-listed go stays yours where its first try can't reach GitHub."""

import isolation  # noqa: F401
import json
import unittest

import test_land
from workshop.engine_base import DROPPED, MERGE_HEADS, MERGES
from workshop.merging import finish_merges, merge_listed
from workshop.shell import Offline


class YourListedGoRetry(test_land.Lands):
    def test_an_offline_approval_leaves_your_go_free_of_the_tick(self):
        self.tools.mark_ready = lambda work, url: (self.tools.pr.update(isDraft=False), setattr(self.tools, "ci", test_land.RUNNING))
        self.tick()
        listing = self.other("DE-5", status="waiting", independent=True, offered=True, read_head="a1")
        folder = self.engine.store.files(listing)
        (folder / MERGES).write_text(f"{test_land.URL}\n", encoding="utf-8")
        (folder / MERGE_HEADS).write_text(json.dumps({test_land.URL: "a1"}), encoding="utf-8")
        self.engine.person, self.tools.pr["reviewDecision"] = True, "APPROVED"

        def offline(url, body):
            self.tools.approve = lambda url, body: None
            raise Offline("gh couldn't reach GitHub")

        self.tools.approve = offline
        merge_listed(self.engine, self.cfg(), listing)
        self.engine.person, self.labels = False, ["size-s", "risk-high"]
        self.tools.ci, self.now = test_land.GREEN, self.now + 200
        finish_merges(self.engine, self.cfg())
        self.assertEqual((self.engine.store.read(DROPPED), self.merged), ({}, [(test_land.URL, "a1")]))


for name in [name for name in dir(test_land.Lands) if name.startswith("test_")]:
    setattr(YourListedGoRetry, name, None)  # its tests run in test_land.py


if __name__ == "__main__":
    unittest.main()
