"""A capital Yes is not a change to the plan."""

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

    def test_a_capital_yes_does_not_reject_the_gate(self):
        self.stop("1", status="waiting", step=1, reason="Accept the plan?")
        number = str(self.only()["number"])
        with mock.patch("workshop.engine.Engine.reject") as rejected, mock.patch("workshop.engine.Engine.approve"), mock.patch("workshop.engine.Engine.explain", return_value=""):
            self.run_main("decide", number, "Yes")
        rejected.assert_not_called()
