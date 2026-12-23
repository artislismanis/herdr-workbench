"""A listed go at an older commit puts no approval on the tick's update."""

import isolation  # noqa: F401
import contextlib
import io
import json
import unittest
from unittest import mock

import test_land
from workshop.engine_base import MERGE_HEADS, MERGES, MERGING
from workshop.merging import finish_merges, merge_listed
from workshop.shell import Offline


class ListedGoApprovesWhatYouSaw(test_land.Lands):
    def test_no_approval_goes_on_an_update_of_a_commit_you_never_saw(self):
        for offline in (False, True):
            with self.subTest(offline=offline):
                self.setUp()
                self.listed_go_at_a_commit_from_before_the_tick(offline)
                self.assertEqual((self.tools.approve.call_count, self.merged), (0, []))

    def listed_go_at_a_commit_from_before_the_tick(self, offline):
        self.tick_waits()
        self.tools.heads, self.tools.ci_head, self.tools.ci = ["a2"], "a2", test_land.GREEN
        self.tools.parents = lambda url, sha: ["a1", "b1"]
        saved = self.engine.store.read(MERGING)
        self.engine.store.write(MERGING, {url: entry | {"base": "b1", "ready": False, "checks": ["ci"]} for url, entry in saved.items()})
        self.now += 200
        listing = self.other("DE-5", status="waiting", independent=True, offered=True, read_head="a0")
        folder = self.engine.store.files(listing)
        (folder / MERGES).write_text(f"{test_land.URL}\n", encoding="utf-8")
        (folder / MERGE_HEADS).write_text(json.dumps({test_land.URL: "a0"}), encoding="utf-8")
        self.tools.approve = mock.Mock()
        read = self.tools.checks
        if offline:
            self.tools.checks = mock.Mock(side_effect=Offline("offline"))
        with contextlib.redirect_stdout(io.StringIO()), mock.patch.object(self.engine, "answer"):
            if offline:  # no go is taken, and the tick goes on with its own
                with self.assertRaises(Offline):
                    merge_listed(self.engine, self.cfg(), listing)
                self.tools.checks, self.engine.person = read, False
                finish_merges(self.engine, self.cfg())
            else:
                merge_listed(self.engine, self.cfg(), listing)


for name in [name for name in dir(test_land.Lands) if name.startswith("test_")]:
    setattr(ListedGoApprovesWhatYouSaw, name, None)  # its tests run in test_land.py


if __name__ == "__main__":
    unittest.main()
