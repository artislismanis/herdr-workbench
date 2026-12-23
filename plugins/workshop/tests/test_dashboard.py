import isolation  # noqa: F401
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DASHBOARD = ROOT / "telemetry" / "claude-code-dashboard.json"
LOKI = ROOT / "telemetry" / "loki-config.yaml"
COMPOSE = ROOT / "telemetry" / "compose.yaml"
DOC = ROOT / "docs" / "how-to" / "track-claude-code-spend.md"
SELECTOR = '{service_name="claude-code"}'
BARS = {5: "Spend by model", 6: "Spend by repo", 11: "Spend by round", 12: "Spend by step", 13: "Spend by host"}


def panels():
    return {p["id"]: p for p in json.loads(DASHBOARD.read_text(encoding="utf-8"))["panels"]}


def queries(panel):
    return [t.get("expr") or t.get("expression") for t in panel["targets"]]


def balanced(text):
    stack = []
    pairs = {")": "(", "]": "[", "}": "{"}
    quote = None
    for ch in text:
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'`":
            quote = ch
        elif ch in "([{":
            stack.append(ch)
        elif ch in pairs:
            if not stack or stack.pop() != pairs[ch]:
                return False
    return not stack and quote is None


class Dashboard(unittest.TestCase):
    def test_keeps_its_identity(self):
        d = json.loads(DASHBOARD.read_text(encoding="utf-8"))
        self.assertEqual((d["uid"], d["title"]), ("claude-code-usage", "Claude Code usage"))

    def test_each_panel_has_the_type_that_fits_its_question(self):
        p = panels()
        for pid, title in BARS.items():
            with self.subTest(panel=title):
                self.assertEqual((p[pid]["title"], p[pid]["type"]), (title, "timeseries"))
                custom = p[pid]["fieldConfig"]["defaults"]["custom"]
                self.assertEqual((custom["drawStyle"], custom["stacking"]["mode"]), ("bars", "normal"))
        self.assertEqual((p[10]["title"], p[10]["type"]), ("Spend by size and risk", "table"))
        self.assertEqual(p[6]["gridPos"]["w"], p[12]["gridPos"]["w"])

    def test_each_chart_buckets_by_one_day(self):
        p = panels()
        for pid in BARS:
            with self.subTest(panel=BARS[pid]):
                self.assertEqual(p[pid]["interval"], "1d")
                for t in p[pid]["targets"]:
                    if "expr" in t:
                        self.assertEqual(t["step"], "1d")
                        self.assertIn("[1d]", t["expr"])
                        self.assertNotIn("$__interval", t["expr"])

    def test_repo_and_step_keep_the_top_five_and_sum_the_rest_as_other(self):
        p = panels()
        for pid, label in ((6, "repo"), (12, "step")):
            with self.subTest(label=label):
                loki, expression = queries(p[pid])
                self.assertIn(f"sum by ({label})", loki)
                self.assertIn(f"{{{{ .{label} }}}}", loki)
                self.assertIn("ORDER BY SUM(__value__) DESC LIMIT 5", expression)
                self.assertIn("ELSE 'other'", expression)
                self.assertTrue(p[pid]["targets"][0]["hide"])

    def test_rounds_from_four_fold_into_one_series(self):
        expr = queries(panels()[11])[0]
        fold = re.search(r'regexReplaceAll "([^"]*)" \.round "4\+"', expr)
        self.assertIsNotNone(fold)
        for rnd, folded in (("0", False), ("3", False), ("4", True), ("9", True), ("12", True)):
            self.assertEqual(bool(re.search(fold.group(1), rnd)), folded, rnd)

    def test_cell_is_split_into_size_and_risk(self):
        panel = panels()[10]
        expr = queries(panel)[0]
        self.assertIn("sum by (size, risk)", expr)
        self.assertIn("size=", expr)
        self.assertIn("risk=", expr)
        self.assertNotIn("by (cell)", expr)
        matrix = [t for t in panel["transformations"] if t["id"] == "groupingToMatrix"][0]["options"]
        self.assertEqual((matrix["rowField"], matrix["columnField"]), ("size", "risk"))

    def test_every_spend_query_reads_cost_of_api_requests_from_loki(self):
        for pid in (5, 6, 10, 11, 12, 13):
            loki = queries(panels()[pid])[0]
            with self.subTest(panel=pid):
                self.assertIn(SELECTOR, loki)
                self.assertIn('event_name="api_request"', loki)
                self.assertIn("unwrap cost_usd", loki)

    def test_brackets_braces_and_quotes_come_in_pairs(self):
        for pid, panel in panels().items():
            for q in queries(panel):
                with self.subTest(panel=pid, query=q[:40]):
                    self.assertTrue(balanced(q))

    def test_doc_says_what_each_panel_answers(self):
        doc = DOC.read_text(encoding="utf-8")
        for panel in panels().values():
            with self.subTest(panel=panel["title"]):
                self.assertTrue(panel["title"] in doc, panel["title"])
        for group in ("model", "repo", "step", "size", "risk", "round", "host"):
            self.assertRegex(doc, rf"(?m)^- .*`{group}`", group)


class GapNames(unittest.TestCase):
    SPLITS = {6: ("repo",), 7: ("ticket", "step"), 8: ("step",), 9: ("repo", "ticket", "step"), 10: ("size", "risk"), 11: ("round",), 12: ("step",), 13: ("host",)}

    def templates(self):
        for pid, labels in self.SPLITS.items():
            for q in queries(panels()[pid]):
                if "api_request" not in q:
                    continue
                for label in labels:
                    found = re.search(rf"[ ,]{label}=`([^`]*)`", q)
                    self.assertIsNotNone(found, (pid, label))
                    yield pid, label, found[1]

    def test_each_split_names_a_lead_and_your_own_session(self):
        for pid, label, template in self.templates():
            with self.subTest(panel=pid, label=label):
                self.assertIn('{{ else if eq .role "lead" }}lead', template)
                self.assertIn("{{ else if not (or .repo .ticket .step .role .cell .round) }}own session", template)

    def test_each_split_but_host_names_a_one_shot_call(self):
        for pid, label, template in self.templates():
            with self.subTest(panel=pid, label=label):
                self.assertEqual("{{ else if not (or .role .cell .round) }}one-shot" in template, label != "host")

    def test_doc_explains_each_gap_name(self):
        doc = DOC.read_text(encoding="utf-8")
        for name in ("lead", "own session", "one-shot", "no host", "no ticket", "none", "untagged"):
            with self.subTest(name=name):
                self.assertRegex(doc, rf"(?m)^- `{name}`: ")


class HostPicker(unittest.TestCase):
    def test_host_variable_is_multi_select_with_all_as_default(self):
        variables = json.loads(DASHBOARD.read_text(encoding="utf-8"))["templating"]["list"]
        self.assertEqual([v["name"] for v in variables], ["host"])
        host = variables[0]
        self.assertTrue(host["multi"] and host["includeAll"])
        self.assertEqual(host["current"]["value"], ["$__all"])

    def test_loki_indexes_host_and_compose_mounts_the_config(self):
        loki = LOKI.read_text(encoding="utf-8")
        self.assertIn("action: index_label", loki)
        self.assertRegex(loki, r"attributes:\n\s+- host\n")
        self.assertNotIn("ignore_defaults", loki)
        self.assertIn("./loki-config.yaml:/otel-lgtm/loki-config.yaml", COMPOSE.read_text(encoding="utf-8"))

    def test_loki_takes_records_as_old_as_the_first_event(self):
        self.assertIn("reject_old_samples_max_age: 8760h", LOKI.read_text(encoding="utf-8"))

    def test_all_matches_a_request_with_no_host(self):
        host = json.loads(DASHBOARD.read_text(encoding="utf-8"))["templating"]["list"][0]
        self.assertTrue(re.fullmatch(host["allValue"], ""))

    def test_every_query_filters_on_host_before_it_unwraps(self):
        for pid, panel in panels().items():
            for q in queries(panel):
                if "api_request" not in q:
                    continue
                with self.subTest(panel=pid, query=q[:40]):
                    self.assertEqual(q.count("api_request"), q.count('host=~"$host"'))
                    self.assertTrue(balanced(q))
                    for part in q.split("api_request")[1:]:
                        if "unwrap" in part:
                            self.assertLess(part.index('host=~"$host"'), part.index("unwrap"))

    def test_spend_by_host_names_a_blank_host(self):
        expr = queries(panels()[13])[0]
        self.assertIn("sum by (host)", expr)
        self.assertIn("{{ else }}no host{{ end }}", expr)
        self.assertTrue(expr.startswith("topk("))

    def test_stats_and_spend_by_host_read_the_same_events(self):
        p = panels()
        by_host = queries(p[13])[0].split("| label_format")[0].split("topk(20, sum by (host) (sum_over_time(")[1]
        stat = queries(p[1])[0]
        self.assertIn(by_host.strip(), stat)

    def test_doc_names_the_variable_and_the_panel(self):
        doc = DOC.read_text(encoding="utf-8")
        self.assertIn("`host` variable", doc)
        self.assertIn("Spend by host", doc)
