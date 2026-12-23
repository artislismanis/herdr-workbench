"""A dropped go with no head on the list must not merge on yes."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_asks as base
from cli_patch import cli_patch
from workshop.features import asks


class Finding(unittest.TestCase):
    setUp, save, stop, pr = base.Listed.setUp, base.Listed.save, base.Listed.stop, base.Listed.pr
    run_main, listed, only, decided = base.Listed.run_main, base.Listed.listed, base.Listed.only, base.Listed.decided

    def test_yes_never_merges_a_head_the_list_did_not_have(self):
        self.store.write("dropped-merges.json", {base.PR: {"why": "checks failed", "run": "", "told": True}})
        number = str(self.only()["number"])
        with mock.patch.object(asks, "merge_refusal", return_value=""), mock.patch.object(asks, "repo_of", return_value=("r", "9")), cli_patch("merge", return_value="Merged.") as merged:
            self.run_main("decide", number, "yes")
        self.assertNotIn("", [call.args[3] for call in merged.call_args_list])
