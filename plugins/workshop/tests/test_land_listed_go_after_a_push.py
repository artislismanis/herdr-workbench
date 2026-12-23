"""A listed go given offline, after a push, still answers its run once given again."""

import isolation  # noqa: F401
import json
import unittest

import test_land
from workshop.engine_base import MERGE_HEADS, MERGES
from workshop.merging import merge_listed
from workshop.shell import Offline


class ListedGoAfterAPush(test_land.Lands):
    def test_the_run_that_listed_it_is_answered(self):
        def ready(work, url):
            self.tools.pr.update(isDraft=False)
            self.tools.ci = test_land.GREEN + [{"name": "eval", "state": "IN_PROGRESS", "link": ""}]

        self.tools.mark_ready = ready
        self.tick()
        lister = self.other("DE-8", pr="", status="waiting", independent=True, offered=True, read_head="a2")
        folder = self.engine.store.files(lister)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / MERGES).write_text(f"{test_land.URL}\n", encoding="utf-8")
        (folder / MERGE_HEADS).write_text(json.dumps({test_land.URL: "a2"}), encoding="utf-8")
        self.tools.ci_head, self.tools.parents = "a2", lambda url, sha: ["a1"]
        read, self.engine.person = self.tools.checks, True

        def down(url):
            raise Offline("no network")

        self.tools.checks = down
        with self.assertRaises(Offline):
            merge_listed(self.engine, self.cfg(), lister)
        self.tools.checks, self.tools.ci = read, test_land.GREEN
        self.tools.approve = lambda url, body: None
        merge_listed(self.engine, self.cfg(), lister)
        self.assertFalse((folder / MERGES).exists())


for name in [name for name in dir(test_land.Lands) if name.startswith("test_")]:
    setattr(ListedGoAfterAPush, name, None)  # its tests run in test_land.py


if __name__ == "__main__":
    unittest.main()
