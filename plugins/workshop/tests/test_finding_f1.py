"""A push after the list is read must not be merged."""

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

    def test_a_push_after_the_list_was_read_is_not_merged_on_yes(self):
        self.pr()
        number = str(self.only()["number"])
        self.pr(head="fff9999")
        with mock.patch.object(asks, "merge_refusal", return_value=""), mock.patch.object(asks, "repo_of", return_value=("r", "9")), cli_patch("merge", return_value="Merged.") as merged:
            self.run_main("decide", number, "yes")
        self.assertNotIn("fff9999", [call.args[3] for call in merged.call_args_list])
