"""A Principal question saved with no pick never stops `needs-you`."""

import isolation  # noqa: F401
import json
import unittest

import test_asks as base
from workshop import __main__ as cli


class Finding(unittest.TestCase):
    setUp, save, stop = base.Listed.setUp, base.Listed.save, base.Listed.stop
    run_main, listed = base.Listed.run_main, base.Listed.listed

    def test_a_card_with_no_pick_keeps_the_list(self):
        self.stop("1")
        card = {"ask": "Which?", "why_now": [], "options": [], "why": "", "holds_up": "r/1"}
        row = {"number": 2, "since": "2026-12-01T00:00:00+00:00", "card": card}
        (cli.state_root() / "asks.json").write_text(json.dumps({"rows": {"lead|2|x": row}}))
        self.assertIn("r/1", [one["ref"] for one in self.listed()])
