"""An empty Holds up line is refused."""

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

    def test_an_empty_holds_up_line_adds_nothing(self):
        (self.tmp / "card.md").write_text(base.CARD.replace("Option 1:", "Holds up:\nOption 1:"), encoding="utf-8")
        code, _, err = self.run_main("ask", str(self.tmp / "card.md"))
        self.assertEqual(code, 1, err)
        self.assertEqual(self.listed(), [])
