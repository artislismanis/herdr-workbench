import isolation  # noqa: F401
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DASHBOARD = ROOT / "telemetry" / "claude-code-dashboard.json"
DOC = ROOT / "docs" / "how-to" / "track-claude-code-spend.md"


def queries(pid):
    panel = {p["id"]: p for p in json.loads(DASHBOARD.read_text(encoding="utf-8"))["panels"]}[pid]
    return [t.get("expr") or t.get("expression") for t in panel["targets"]]


def keeps_top(query, n):
    return re.search(rf"topk\(\s*{n}\b|LIMIT\s+{n}\b", query, re.IGNORECASE) is not None


class TopN(unittest.TestCase):
    def test_work_item_table_keeps_the_top_20_and_drops_model(self):
        qs = queries(7)
        self.assertTrue(any(keeps_top(q, 20) for q in qs), qs)
        for q in qs:
            self.assertNotRegex(q, r"\bmodel\b")

    def test_cache_writes_keep_the_top_ten_steps(self):
        for q in queries(8):
            self.assertTrue(keeps_top(q, 10), q)

    def test_doc_does_not_list_model_for_the_work_item_table(self):
        line = next(x for x in DOC.read_text(encoding="utf-8").splitlines() if "Spend by work item and step" in x)
        self.assertNotIn("model", line)


class SeriesCap(unittest.TestCase):
    def test_every_grouped_loki_query_caps_its_series_in_logql(self):
        for panel in json.loads(DASHBOARD.read_text(encoding="utf-8"))["panels"]:
            for t in panel.get("targets", []):
                expr = t.get("expr", "")
                if "sum by" in expr and t["datasource"]["type"] == "loki":
                    self.assertIn("topk(", expr, (panel["id"], expr))

    def test_work_item_table_caps_work_items_before_it_splits_by_step(self):
        expr = queries(7)[0]
        self.assertRegex(expr, r"and on \(ticket\) topk\(20, sum by \(ticket\)")
