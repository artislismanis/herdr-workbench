import isolation  # noqa: F401
import json
import math
import re
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DASHBOARD = ROOT / "telemetry" / "claude-code-dashboard.json"
LOKI = ROOT / "telemetry" / "loki-config.yaml"
COMPOSE = ROOT / "telemetry" / "compose.yaml"
DOC = ROOT / "docs" / "how-to" / "track-claude-code-spend.md"
SELECTOR = '{service_name="claude-code"}'
BARS = {5: "Spend by model", 6: "Spend by repo", 11: "Spend by round", 12: "Spend by step", 13: "Spend by host"}
PR_RUN = "(ci|conflict|pr|reply|rev)-[0-9]+"  # the keys workshop/launch.py gives a run from a PR


def panels():
    return {p["id"]: p for p in json.loads(DASHBOARD.read_text(encoding="utf-8"))["panels"]}


def queries(panel):
    return [t.get("expr") or t.get("expression") for t in panel.get("targets", [])]


def run_sql(query, **frames):
    """Runs a panel's SQL in SQLite, over one table for each query it reads."""
    with closing(sqlite3.connect(":memory:")) as db:
        db.create_function("SUBSTRING_INDEX", 3, lambda text, sep, n: sep.join(text.split(sep)[:n] if n > 0 else text.split(sep)[n:]))
        db.create_function("FLOOR", 1, math.floor)
        db.create_function("CEIL", 1, math.ceil)
        db.create_function("CONCAT", -1, lambda *parts: "".join(map(str, parts)))
        for name, (columns, rows) in frames.items():
            db.execute(f"CREATE TABLE {name} ({', '.join(columns)})")
            db.executemany(f"INSERT INTO {name} VALUES ({', '.join('?' * len(columns))})", rows)
        found = db.execute(query)
        return [dict(zip([c[0] for c in found.description], row)) for row in found]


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

    def test_size_and_risk_reads_one_series_a_work_item_and_the_requests_of_each_cell(self):
        spend, requests, _ = queries(panels()[10])
        self.assertIn("sum by (repo, ticket, cell) (sum_over_time(", spend)
        self.assertIn("sum by (cell) (count_over_time(", requests)
        for q in (spend, requests):
            self.assertIn(f'| cell=~".+-.+" | ticket!="" | ticket!~"{PR_RUN}"', q)

    def test_size_and_risk_works_out_what_a_work_item_costs(self):
        spend = [("S-low", c) for c in (10.0, 1.0, 3.0, 2.0)] + [("S-medium", c) for c in (100.0, 10.0, 16.0, 12.0, 14.0)]
        rows = run_sql(queries(panels()[10])[2], A=(("cell", "__value__"), spend), B=(("cell", "__value__"), [("S-low", 6.0), ("S-medium", 5.0)]))
        self.assertEqual(
            rows,
            [
                {"Size": "S", "Risk": "medium", "Work items": 5, "Spend": 152, "Spend per work item": 30.4, "Middle work item": 14, "Dearest work item": 100, "Requests per work item": 1, "Note": ""},
                {"Size": "S", "Risk": "low", "Work items": 4, "Spend": 16, "Spend per work item": 4, "Middle work item": 2.5, "Dearest work item": 10, "Requests per work item": 1.5, "Note": "fewer than 5 work items"},
            ],
        )

    def test_spend_outside_a_size_and_risk_takes_every_other_request(self):
        self.assertEqual((panels()[14]["title"], panels()[14]["type"]), ("Spend outside a size and risk", "table"))
        gaps, total, share = queries(panels()[14])
        self.assertIn("sum by (kind)", gaps)
        self.assertIn(f'| cell!~".+-.+" or ticket="" or ticket=~"{PR_RUN}" |', gaps)
        self.assertIn('kind=`{{ if and .ticket (contains "-" .cell) }}PR run{{ else if .cell }}{{ .cell }}', gaps)
        self.assertEqual(total, queries(panels()[1])[0])
        rows = run_sql(share, A=(("kind", "__value__"), [("one-shot", 1.0), ("lead", 5.0)]), B=(("__value__",), [(20.0,)]))
        self.assertEqual(rows, [{"Kind": "lead", "Spend": 5, "Share of total": 0.25}, {"Kind": "one-shot", "Spend": 1, "Share of total": 0.05}])

    def test_lead_spend_is_over_distinct_merged_work_items(self):
        panel = panels()[15]
        self.assertEqual((panel["title"], panel["type"]), ("Lead spend per merged work item", "stat"))
        spend, work_items = queries(panel)[0].split(" / ")
        self.assertIn('| role=~"principal|lead" | unwrap cost_usd', spend)
        self.assertTrue(work_items.startswith('count(count by (repo, ticket) (count_over_time({service_name="workshop"} | type="merged"'), work_items)

    def test_more_work_items_than_loki_allows_is_an_error_and_not_a_cut_list(self):
        limit = int(re.search(r"(?m)^  max_query_series: (\d+)", LOKI.read_text(encoding="utf-8"))[1])
        cap = int(re.match(r"topk\((\d+),", queries(panels()[10])[0])[1])
        self.assertGreater(limit, 500)
        self.assertGreater(cap, limit)

    def test_every_spend_query_reads_cost_of_api_requests_from_loki(self):
        for pid in (5, 6, 10, 11, 12, 13, 14, 15):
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
    SPLITS = {6: ("repo",), 7: ("ticket", "step"), 8: ("step",), 9: ("repo", "ticket", "step"), 11: ("round",), 12: ("step",), 13: ("host",), 14: ("kind",)}

    def templates(self):
        total = queries(panels()[1])[0]
        for pid, labels in self.SPLITS.items():
            for q in queries(panels()[pid]):
                if "api_request" not in q or q == total:
                    continue
                for label in labels:
                    found = re.search(rf"[ ,]{label}=`([^`]*)`", q)
                    self.assertIsNotNone(found, (pid, label))
                    yield pid, label, found[1]

    def test_each_split_names_a_lead_and_your_own_session(self):
        for pid, label, template in self.templates():
            with self.subTest(panel=pid, label=label):
                self.assertIn('{{ else if or (eq .role "principal") (eq .role "lead") (eq .role "operator") }}{{ .role }}', template)
                self.assertIn("{{ else if not (or .repo .ticket .step .role .cell .round) }}own session", template)

    def test_each_split_but_host_names_a_one_shot_call(self):
        for pid, label, template in self.templates():
            with self.subTest(panel=pid, label=label):
                self.assertEqual("{{ else if not (or .role .cell .round) }}one-shot" in template, label != "host")

    def test_doc_explains_each_gap_name(self):
        doc = DOC.read_text(encoding="utf-8")
        for name in ("principal", "lead", "operator", "own session", "one-shot", "no host", "no work item", "none", "untagged"):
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
                    self.assertEqual(q.count("{service_name="), q.count('host=~"$host"'))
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


class StepCosts(unittest.TestCase):
    """The row that reads Prometheus, which keeps the advisor apart from the model that calls it."""

    SPEND, SHARE, TOKENS = 17, 18, 19
    COST, TOKEN = "claude_code_cost_usage_USD_total", "claude_code_token_usage_tokens_total"
    MAIN = 'type=~"cacheRead|cacheCreation"'

    def marks(self):
        return {a["name"]: a for a in json.loads(DASHBOARD.read_text(encoding="utf-8"))["annotations"]["list"]}

    def exprs(self):
        panel_exprs = [t["expr"] for pid in (self.SPEND, self.SHARE, self.TOKENS) for t in panels()[pid]["targets"] if "expr" in t]
        return panel_exprs + [a["expr"] for a in self.marks().values()]

    def test_the_row_holds_the_three_charts(self):
        p = panels()
        self.assertEqual((p[16]["type"], p[16]["title"]), ("row", "What each step costs over time"))
        for pid in (self.SPEND, self.SHARE, self.TOKENS):
            with self.subTest(panel=p[pid]["title"]):
                self.assertEqual((p[pid]["type"], p[pid]["interval"]), ("timeseries", "1d"))
                self.assertGreater(p[pid]["gridPos"]["y"], p[16]["gridPos"]["y"])
                self.assertIn("runs over midnight counts in both days", p[pid]["description"])
        self.assertEqual(max(x["gridPos"]["y"] for x in p.values() if x["id"] < 16), 51)

    def test_every_query_takes_the_highest_value_of_each_session_in_a_day(self):
        for expr in self.exprs():
            with self.subTest(expr=expr[:60]):
                self.assertNotIn("increase(", expr)
                self.assertNotIn("rate(", expr)
                self.assertTrue(balanced(expr))
                reads = expr.count(self.COST) + expr.count(self.TOKEN)
                self.assertEqual(len(re.findall(r"max_over_time\(claude_code_\w+\{[^}]*\}\[1d\] offset -1d\)", expr)), reads)
                self.assertEqual(expr.count('host=~"$host"'), reads)

    def test_each_chart_reads_its_own_figure(self):
        p = panels()
        spend = queries(p[self.SPEND])[0]
        self.assertTrue(spend.startswith("sum by (step, model) ("))
        self.assertIn(self.COST, spend)
        tokens = queries(p[self.TOKENS])[0]
        self.assertTrue(tokens.startswith("sum by (step) ("))
        self.assertIn(f'{self.TOKEN}{{type="output"', tokens)

    def test_share_is_what_goes_to_any_model_but_the_main_one(self):
        cost = queries(panels()[self.SPEND])[0]
        main = f"topk by (step) (1, {cost.replace(self.COST + '{', self.TOKEN + '{' + self.MAIN + ', ')})"
        total = f"sum by (step) ({cost})"
        outside = f"sum by (step) ({cost} unless on (step, model) {main})"
        self.assertEqual(queries(panels()[self.SHARE]), [f"({outside} or 0 * {total}) / {total} and on (step) {main}"])

    def test_no_chart_runs_sql_as_it_fails_on_an_empty_range(self):
        for pid in (self.SPEND, self.SHARE, self.TOKENS):
            with self.subTest(panel=pid):
                self.assertEqual({t["datasource"]["type"] for t in panels()[pid]["targets"]}, {"prometheus"})

    def test_a_blank_step_gets_the_gap_name_of_the_other_panels(self):
        cases = {
            "qa": {"step": "qa", "role": "run", "repo": "r"},
            **{role: {"role": role, "repo": "r"} for role in ("principal", "lead", "operator")},
            "own session": {},
            "one-shot": {"repo": "r", "ticket": "1"},
            "untagged": {"role": "run", "repo": "r", "ticket": "1"},
        }
        for pid in (self.SPEND, self.SHARE, self.TOKENS):
            for expr in (t["expr"] for t in panels()[pid]["targets"] if "expr" in t):
                joined = re.search(r'"gap", ";", ((?:"\w+"(?:, )?)+)\)', expr)[1]
                rules = re.findall(r'"step", "([^"]+)", "gap", "([^"]+)"\)', expr)
                for name, tags in cases.items():
                    with self.subTest(panel=pid, name=name):
                        gap = ";".join(tags.get(label, "") for label in re.findall(r"\w+", joined))
                        step = tags.get("step", "")
                        for value, pattern in rules:
                            step = found.expand(value.replace("$", "\\")) if (found := re.fullmatch(pattern, gap)) else step
                        self.assertEqual(step, name)

    def test_each_chart_marks_a_new_version_and_a_new_main_model(self):
        marks = self.marks()
        self.assertEqual({n: a["titleFormat"] for n, a in marks.items()}, {"Claude Code version": "Claude Code {{service_version}}", "Main model of a step": "{{step}}: {{model}}"})
        for mark in marks.values():
            with self.subTest(mark=mark["name"]):
                self.assertTrue(mark["enable"])
                self.assertEqual(mark["filter"], {"exclude": False, "ids": [self.SPEND, self.SHARE, self.TOKENS]})
                self.assertEqual((mark["step"], mark["target"]["expr"]), ("1d", mark["expr"]))
                self.assertIn("[14d:1d] offset 12h", mark["expr"])
        self.assertIn("unless on (service_version) topk", marks["Claude Code version"]["expr"])
        model = marks["Main model of a step"]["expr"]
        self.assertIn("unless on (step, model) topk by (step)", model)
        self.assertIn("and on (step) topk by (step)", model)
        self.assertEqual(model.count(self.MAIN), model.count(self.TOKEN))

    def test_doc_gives_the_queries_that_compare_the_two_sources(self):
        doc = DOC.read_text(encoding="utf-8")
        self.assertIn('sum(max_over_time(claude_code_cost_usage_USD_total{step="ai-review"}[1d]))', doc)
        self.assertIn('sum(sum_over_time({service_name="claude-code"} | event_name="api_request" | step="ai-review" | unwrap cost_usd [1d]))', doc)
        self.assertNotIn("The dashboard reads cost from these events in Loki, not from Prometheus", doc)
