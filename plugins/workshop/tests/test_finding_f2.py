"""A go that ends inside the merge stays on the list."""

import isolation  # noqa: F401
import json  # noqa: F401
import unittest
from unittest import mock

import test_asks as base
from cli_patch import cli_patch  # noqa: F401
from workshop.engine_base import drop_merge  # noqa: F401
from workshop.features import asks  # noqa: F401
from workshop.shell import ToolError  # noqa: F401


class Finding(unittest.TestCase):
    setUp, save, stop, pr = base.Listed.setUp, base.Listed.save, base.Listed.stop, base.Listed.pr
    run_main, listed, only, decided = base.Listed.run_main, base.Listed.listed, base.Listed.only, base.Listed.decided

    def test_a_go_that_ends_inside_the_merge_stays_listed(self):
        self.pr()
        number = str(self.only()["number"])

        def ends(engine, cfg, url, sha):
            engine.store.write("merging.json", {url: {"run": ""}})
            drop_merge(engine.store, url, "conflict-9 started from a commit you didn't see", "r", "conflict-9")
            return "Your go ended."

        with mock.patch.object(asks, "merge_refusal", return_value=""), mock.patch.object(asks, "repo_of", return_value=("r", "9")), cli_patch("merge", side_effect=ends):
            code, _, err = self.run_main("decide", number, "yes")
        self.assertEqual(code, 0, err)
        self.assertEqual([one["kind"] for one in self.listed()], ["merge"])
