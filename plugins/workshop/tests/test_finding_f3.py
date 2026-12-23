"""A stop with several questions says what yes would send."""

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

    def test_several_questions_keep_their_recommendations(self):
        self.stop("1", status="waiting", step=0, reason=f"plan asks: {base.CARD}{base.CARD.replace('widgets', 'gadgets')}")
        self.assertIn("it keeps them apart", json.dumps(self.only()))
