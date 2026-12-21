import isolation  # noqa: F401
import json
import unittest
from pathlib import Path

DASHBOARD = Path(__file__).resolve().parents[3] / "telemetry" / "claude-code-dashboard.json"


class Dashboard(unittest.TestCase):
    def test_spend_is_summed_by_cell_and_by_round(self):
        queries = [t["expr"] for panel in json.loads(DASHBOARD.read_text(encoding="utf-8"))["panels"] for t in panel["targets"]]
        for tag in ("cell", "round"):
            with self.subTest(tag=tag):
                self.assertTrue(any(q.startswith(f"sum by ({tag}) (") and "unwrap cost_usd" in q for q in queries))
