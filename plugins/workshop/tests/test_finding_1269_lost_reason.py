"""A go that GitHub can't take changes nothing: docs/how-to/deploy.md."""

import isolation  # noqa: F401
import json
import unittest
from unittest import mock

from fakes import to_draft
from workshop.engine_base import MERGING
from workshop.merging import merge_listed
from workshop.shell import Offline
from test_merge_wait import LOWER, URL, Waits


class LostReason(Waits):
    def test_a_listed_go_that_isnt_taken_leaves_a_cancelled_pr_cancelled(self):
        lister = self.engine.start("repo", "DE-0", self.root, "main", to_draft(), self.source)
        folder = self.engine.store.files(lister)
        (folder / "merges.md").write_text(f"{URL}\n{LOWER}\n", encoding="utf-8")
        (folder / "merge-heads.json").write_text(json.dumps({URL: "a1", LOWER: "a1", "held": {URL: "you cancelled the merge"}}), encoding="utf-8")
        self.engine.answer, self.tools.approve = mock.Mock(), lambda url, body: None
        self.tools.pr["isDraft"], landed = False, []
        self.tools.merge = lambda url, admin, sha: (landed.append(url), self.land(url, admin, sha))
        self.engine.store.write(MERGING, {LOWER: {"tick": True, "approved": "a1", "from": "a1", "branch": "main", "checks": [], "since": self.now, "rounds": 0, "run": ""}})
        with mock.patch.object(self.tools, "checks", side_effect=Offline("no network")), self.assertRaises(Offline):
            merge_listed(self.engine, self.cfg, lister)  # "your go isn't taken"
        merge_listed(self.engine, self.cfg, lister, old_go=True)  # as cancelling another listed PR does
        self.assertNotIn(URL, landed)


if __name__ == "__main__":
    unittest.main()
