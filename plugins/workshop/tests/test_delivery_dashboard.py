import isolation  # noqa: F401
import json
import re
import unittest
from datetime import UTC, datetime
from pathlib import Path

from test_dashboard import balanced, run_sql
from workshop.events import logged_as, table
from workshop.features.otel import record

ROOT = Path(__file__).resolve().parents[3]
DASHBOARD = ROOT / "telemetry" / "delivery-dashboard.json"
SPEND = ROOT / "telemetry" / "claude-code-dashboard.json"
DOC = ROOT / "docs" / "how-to" / "see-delivery-over-time.md"
QUESTIONS = ["Are we faster?", "Where does the time go?", "Is the quality holding?", "What does it cost?", "What changed?"]
FILTER = re.compile(r'(\w+)(=~|!=|!~|=)"([^"]*)"')
STAGE = re.compile(r'\| (\w+(?:=~|!=|!~|=)"[^"]*"(?: or \w+(?:=~|!=|!~|=)"[^"]*")*)')
DAY = 86400


def dashboard():
    return json.loads(DASHBOARD.read_text(encoding="utf-8"))


def panels():
    return {p["title"]: p for p in dashboard()["panels"] if p["type"] != "row"}


def queries():
    """Every LogQL query, those behind the marks included."""
    return [t["expr"] for p in panels().values() for t in p["targets"] if "expr" in t] + [a["expr"] for a in dashboard()["annotations"]["list"]]


def passes(expr, event):
    """Whether the query's label filters keep this made-up event. A label it lacks reads as empty, as in Loki."""
    def keeps(name, op, wanted):
        found = str(event.get(name, "")).lower() if isinstance(event.get(name), bool) else str(event.get(name, ""))
        hit = bool(re.fullmatch(".*" if wanted == "$host" else wanted, found)) if "~" in op else found == wanted
        return hit != op.startswith("!")

    return all(any(keeps(*one) for one in FILTER.findall(stage)) for stage in STAGE.findall(expr))


def frame(expr, events, value=lambda found: len(found)):
    """What Loki gives SQL for a query: one row for each value of its `by` labels, and the placeholder row."""
    labels = [name.strip() for name in re.search(r"by \(([^)]*)\)", expr).group(1).split(",")]
    series = {}
    for event in events:
        if passes(expr, event):
            series.setdefault(tuple(event.get(name, "") for name in labels), []).append(event)
    placeholder = (*("-" for _ in labels), 0)
    return (*labels, "__value__"), [*((*key, value(found)) for key, found in series.items()), placeholder]


def figures(title, *values):
    """A panel's SQL over the made-up events given to each of its queries."""
    *inputs, last = panels()[title]["targets"]
    frames = {}
    for target, found in zip(inputs, values, strict=True):
        frames[target["refId"]] = found if isinstance(found, tuple) else frame(target["expr"], found)
    return run_sql(last["expression"], **frames)


def work_items(*rows):
    return ("repo", "ticket", "__value__"), [*(("r", str(work_item), value) for work_item, value in rows), ("-", "-", 0)]


def event(type, work_item, ts, **more):
    return {**logged_as(type), "repo": "r", "ticket": str(work_item), "ts": ts, **more}


def sent(type, work_item, ts, **more):
    """The labels of an event as workshop sends it to the store, which gives some fields another name."""
    line = {"at": datetime.fromtimestamp(ts, UTC).isoformat(), **logged_as(type), "repo": "r", "key": str(work_item), **more}
    return {"ts": ts} | {one["key"]: next(iter(one["value"].values())) for one in record(line, table(), 0)["attributes"]}


class Shape(unittest.TestCase):
    def test_title_uid_and_one_row_for_each_question(self):
        found = dashboard()
        self.assertEqual((found["title"], found["uid"]), ("Delivery over time", "workshop-delivery"))
        self.assertNotEqual(found["uid"], json.loads(SPEND.read_text(encoding="utf-8"))["uid"])
        self.assertEqual([p["title"] for p in found["panels"] if p["type"] == "row"], QUESTIONS)

    def test_the_host_picker_is_the_one_of_the_spend_dashboard(self):
        self.assertEqual(dashboard()["templating"], json.loads(SPEND.read_text(encoding="utf-8"))["templating"])

    def test_every_query_filters_on_host_and_balances(self):
        for query in queries():
            with self.subTest(query=query):
                self.assertIn('| host=~"$host"', query)
                self.assertTrue(balanced(query))

    def test_both_marks_are_set_for_every_chart_and_come_from_log_lines(self):
        marks = dashboard()["annotations"]["list"]
        self.assertEqual([m["name"] for m in marks], ["Merges to herdr-workshop", "New models"])
        self.assertIn('type="merged" | host=~"$host" | repo="herdr-workshop"', marks[0]["expr"])
        self.assertIn('type="new_model"', marks[1]["expr"])
        for m in marks:
            self.assertTrue(m["enable"])
            self.assertNotIn("filter", m)  # which would leave some charts out
            self.assertTrue(m["expr"].startswith("{"), m["expr"])
            self.assertEqual(m["target"]["expr"], m["expr"])

    def test_no_query_reads_dollars_from_workshops_events(self):
        for query in queries():
            self.assertNotRegex(query, r"unwrap usd\b")
            if "unwrap cost_usd" in query:
                self.assertIn('{service_name="claude-code"} | event_name="api_request"', query)
        for p in panels().values():
            for t in p["targets"]:
                self.assertNotRegex(t.get("expression", ""), r"\busd\b")


class Faster(unittest.TestCase):
    def test_median_hours_and_merges_by_day_of_merge_with_odd_and_even_counts(self):
        hour, later = 3600, DAY + 3600
        claims = work_items((1, 0), (2, 0), (3, 0), (4, DAY), (5, DAY), (6, DAY), (7, DAY), (8, 0))
        merges = work_items((1, hour), (2, 9 * hour), (3, 2 * hour), (4, later), (5, later + 3 * hour), (6, later + hour), (7, later + 8 * hour))
        self.assertEqual(figures("Hours from start to merge", claims, merges), [{"time": 0, "Median hours": 2}, {"time": DAY * 1000, "Median hours": 3}])
        self.assertEqual(figures("Merges", merges), [{"time": 0, "Merges": 3}, {"time": DAY * 1000, "Merges": 4}])

    def test_start_is_the_first_claim_and_merge_is_merged_at(self):
        claims, merges = [t["expr"] for t in panels()["Hours from start to merge"]["targets"][:2]]
        self.assertIn("min_over_time(", claims)
        self.assertIn('type="claimed"', claims)
        self.assertIn("unwrap ts [30d]", claims)
        self.assertIn("unwrap merged_at", merges)


class Time(unittest.TestCase):
    def test_each_step_has_its_median_minutes_by_day_without_your_own_time(self):
        query = panels()["Median minutes by step"]["targets"][0]["expr"]
        self.assertIn("quantile_over_time(0.5, ", query)
        self.assertIn("by (d, step)", query)
        round_ = {"type": "spent", "launch": "trimmed"}
        self.assertTrue(passes(query, round_))
        self.assertFalse(passes(query, {"type": "spent", "step": "your-review"}))  # it has no launch profile
        self.assertFalse(passes(query, round_ | {"check": True}))

    def test_stops_and_holds_by_the_day_they_began(self):
        moves = [
            *(event("stop", 1, 100), event("board_ask", 1, 200), event("intervened", 1, 300, what="talk"), event("retried", 1, 700)),
            *(event("wait", 1, 1000), event("intervened", 1, 1300, what="override")),
            event("wait", 2, DAY + 100),  # still stopped, so it runs to the last event
            event("claimed", 3, DAY + 1900),
        ]
        held = [event("limit", 4, 500), event("limit", 4, 1100)]
        self.assertEqual(
            figures("Minutes held or stopped", moves, held),
            [{"time": 0, "kind": "Held", "Minutes": 10}, {"time": 0, "kind": "Stopped", "Minutes": 15}, {"time": DAY * 1000, "kind": "Stopped", "Minutes": 30}],
        )

    def test_old_lines_and_new_ones_give_the_same_minutes(self):
        old = lambda type, *rest, **more: event(type, *rest, **more) | {"type": type}  # noqa: E731
        stop, wait, *_, past, _ = "parked|waiting|intervened|answered|approved|rejected|retried|resumed|passed|unparked".split("|")  # in one text, as in the query, or the swap changes them
        moves = [old(stop, 1, 0), old(past, 1, 60), old(wait, 2, 0), old("intervened", 2, 30, what="self-review|your-review".split("|")[0]), old("answered", 2, 120), event("stop", 3, 0), event("overridden", 3, 60)]
        limits = [old("held", 4, 0), old("held", 4, 60), event("limit", 5, 0), event("limit", 5, 60)]
        self.assertEqual(figures("Minutes held or stopped", moves + limits, moves + limits), [{"time": 0, "kind": "Held", "Minutes": 2}, {"time": 0, "kind": "Stopped", "Minutes": 4}])

    def stopped(self, *after):
        """The minutes of a run that stops at 0 and has these events a minute later, in a log that goes on to minute 10."""
        [found] = figures("Minutes held or stopped", [sent("stop", 1, 0), *(sent(type, 1, 60, **more) for type, more in after), sent("claimed", 2, 600)], [])
        return found["Minutes"]

    def test_any_event_with_the_outcome_of_a_run_ends_its_wait(self):
        for kind, outcome in (("posted", "reviewed"), ("replied", "reviewed"), ("swept", "swept"), ("landed", "released"), ("posted", "a word from a later version")):
            with self.subTest(kind, outcome=outcome):
                self.assertEqual(self.stopped((kind, {"outcome": outcome})), 1)
        self.assertEqual(self.stopped(("posted", {})), 10)  # posted mid-round, so the run goes on

    def test_an_ending_with_no_outcome_ends_the_wait_by_its_type(self):
        for kind in ("dropped", "landed"):
            for more in ({}, {"outcome": None}, {"outcome": ""}):
                with self.subTest(kind, more=more):
                    self.assertEqual(self.stopped((kind, more)), 1)
        self.assertEqual(self.stopped(("merged", {}), ("dropped", {"reason": "after the merge"})), 1)

    def test_a_dropped_finding_ends_no_wait(self):
        self.assertEqual(self.stopped(("finding", {"outcome": "dropped"})), 10)

    def test_the_query_names_each_event_that_begins_or_ends_a_wait(self):
        old = {"parked", "waiting", "passed"}  # the store still holds lines sent under these
        names = set(re.search(r'type=~"([^"]*)"', panels()["Minutes held or stopped"]["targets"][0]["expr"])[1].split("|"))
        self.assertEqual(names - old, {"held", "overridden", "intervened", "answered", "approved", "rejected", "retried", "resumed", "unparked", "dropped", "claimed", "landed"})
        self.assertLessEqual(names - old, table().keys())
        self.assertLessEqual(old, names - table().keys())

    def test_a_hold_with_no_end_yet_runs_to_the_last_event(self):
        held = [event("limit", 4, 0), event("limit", 4, 60), event("limit", 4, 600)]
        self.assertEqual(figures("Minutes held or stopped", [event("claimed", 3, 900)], held), [{"time": 0, "kind": "Held", "Minutes": 6}])


class Quality(unittest.TestCase):
    def test_the_share_of_rounds_that_sent_work_back_by_step_and_model(self):
        def round_(work_item, ts, model, **more):
            return event("spent", work_item, ts, step="ai-review", model=model, launch="trimmed", **more)

        def end(work_item, ts, verdict, step="ai-review"):
            return event("step", work_item, ts, step=step, state="done", verdict=verdict)

        rounds = [
            round_(1, 100, "sonnet"),
            round_(1, 101, "haiku", check=True),  # a check call is no second review
            round_(2, 200, "sonnet"),
            round_(2, 900, "opus"),
            event("spent", 1, 300, step="build", model="sonnet", launch="trimmed"),
        ]
        ends = [end(1, 102, "CHANGES_NEEDED"), end(2, 260, "PASS"), end(2, 960, "CHANGES_NEEDED"), end(1, 301, "REJECTED", "build")]
        self.assertEqual(
            figures("Reviews that sent work back", rounds, ends),
            [{"time": 0, "series": "ai-review opus", "Share": 1}, {"time": 0, "series": "ai-review sonnet", "Share": 0.5}],
        )

    def test_rounds_per_merged_work_item_leave_out_your_own_rejection(self):
        sent = [event("sent_to", 1, 10, verdict="CHANGES_NEEDED"), event("sent_to", 1, 20, verdict="FAILED"), event("sent_to", 1, 30, verdict="REJECTED"), event("sent_to", 9, 40, verdict="FAILED")]
        self.assertEqual(figures("Rounds per merged work item", work_items((1, 100), (2, 200)), sent), [{"time": 0, "Rounds": 1}])
        before = re.search(r'type=~"(\w+)\|sent_to"', panels()["Rounds per merged work item"]["targets"][1]["expr"])[1]
        old = [one | {"type": before} for one in sent]  # a line sent before the swap
        self.assertEqual(figures("Rounds per merged work item", work_items((1, 100), (2, 200)), sent + old), [{"time": 0, "Rounds": 2}])


class Cost(unittest.TestCase):
    def test_spend_per_merged_work_item_and_none_from_a_run_on_a_pr(self):
        self.assertEqual(figures("Spend per merged work item", work_items((1, 100), (2, 200)), work_items((1, 3.0), (2, 1.0), (9, 50.0))), [{"time": 0, "Spend": 2}])
        spend = panels()["Spend per merged work item"]["targets"][1]["expr"]
        self.assertFalse(passes(spend, {"event_name": "api_request", "service_name": "claude-code", "ticket": "rev-12"}))

    def test_spend_per_review_counts_a_check_in_the_spend_and_not_in_the_reviews(self):
        by_day = ("d", "step", "__value__")
        spend = by_day, [(0, "ai-review", 3.0), (0, "build", 9.0), ("-", "-", 0)]
        rounds = by_day, [(0, "ai-review", 2), (0, "build", 1), ("-", "-", 0)]
        reviews = ("step", "__value__"), [("ai-review", 2), ("-", 0)]
        self.assertEqual(figures("Spend per review", spend, rounds, reviews), [{"time": 0, "step": "ai-review", "Spend": 1.5}])
        self.assertIn('check=""', panels()["Spend per review"]["targets"][1]["expr"])
        self.assertNotIn("check", panels()["Spend per review"]["targets"][0]["expr"])


class Top(unittest.TestCase):
    def test_each_row_has_a_line_that_resumes_its_own_session(self):
        columns = ("repo", "ticket", "step", "host", "session_id", "__value__")
        placeholder = ("-", "-", "-", "-", "-", 0)
        slow = columns, [("r", "1", "build", "box", "-", 9), ("r", "2", "qa", "box", "abc", 12), placeholder]
        dear = columns, [("r", "3", "ai-review", "nas", "def", 4.5), placeholder]
        rows = figures("Slowest and dearest steps", slow, dear)
        self.assertEqual(
            [(row["List"], row["ticket"], row["host"], row["Minutes"], row["Spend"], row["session_id"], row["Resume"]) for row in rows],
            [("Slowest", "2", "box", 12, None, "abc", "claude --resume abc"), ("Slowest", "1", "box", 9, None, "-", ""), ("Dearest", "3", "nas", None, 4.5, "def", "claude --resume def")],
        )
        for target in panels()["Slowest and dearest steps"]["targets"][:2]:
            self.assertIn("by (repo, ticket, step, host, session_id", target["expr"])

    def test_the_dearest_steps_leave_out_the_principal_the_leads_and_the_operator(self):
        expr = panels()["Slowest and dearest steps"]["targets"][1]["expr"]
        dear = {"event_name": "api_request", "step": "qa"}
        for role in ("principal", "lead", "operator"):
            with self.subTest(role=role):
                self.assertFalse(passes(expr, dear | {"role": role}))
        self.assertTrue(passes(expr, dear | {"role": "run"}))
        self.assertTrue(passes(expr, dear))  # old data has no role

    def test_only_a_uuid_or_a_blank_reaches_the_resume_line(self):
        slow = {"type": "spent", "launch": "trimmed"}
        dear = {"event_name": "api_request", "step": "qa"}
        uuid = "0f8fad5b-d9cb-469f-a165-70867728950e"
        hostile = ("x; touch /tmp/pwned #", f"{uuid}; id", f"id #{uuid}", f"{uuid}\nid", f"$({uuid})", uuid[:-1], uuid.upper())
        for target, row in zip(panels()["Slowest and dearest steps"]["targets"], (slow, dear)):
            expr = target["expr"]
            with self.subTest(query=target["refId"]):
                self.assertTrue(passes(expr, row))
                self.assertTrue(passes(expr, row | {"session_id": uuid}))
                for session in hostile:
                    self.assertFalse(passes(expr, row | {"session_id": session}), session)
                self.assertLess(expr.index("| session_id=~"), expr.index("| label_format"))


class Page(unittest.TestCase):
    def test_the_page_names_each_panel_and_what_the_figures_leave_out(self):
        page = DOC.read_text(encoding="utf-8")
        for title in panels():
            with self.subTest(panel=title):
                self.assertIn(f"**{title}**", page)
        for said in ("delivery-dashboard.json", "files_held", "max_query_series"):
            self.assertIn(said, page)


if __name__ == "__main__":
    unittest.main()
