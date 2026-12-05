import collections
import curses
import json
import re
import shlex
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.backlog import SNAPSHOT  # noqa: E402
from workshop.board import BACKLOG, DELIVERY, NOTE_ROWS, OPERATE, RELEASE_WAIT, REVIEW, WHEEL, Ask, Board  # noqa: E402
from workshop.boardview import pulse, timeline, Line, Span, ago, backlog, waiting, block, cell, clean, columns, deliveries, drill, first_line, full_pile, now_view, operations, limit_style, doing, WORDS, pull, pull_status, pull_story, pulls, recent, refs, run_item, run_style, stage_groups, stage_state, stale, timeline, to_go, usage_line, usage_view, working  # noqa: E402
from workshop.engine import APPROVALS, Engine  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.store import FOCUS, SIZING, Run, Store  # noqa: E402
from workshop.tools import Tools  # noqa: E402

PIPELINE = {"name": "x", "steps": [{"id": "plan", "kind": "agent", "prompt": "tasks.md"}, {"id": "verify", "kind": "agent", "prompt": "ai-review.md"}, {"id": "pr", "kind": "draft_pr"}]}
WIDE = 160


def run(key="1", status="running", **fields):
    return Run(repo="r", key=key, repo_path="/", base="main", pipeline=PIPELINE, status=status, **fields)


def event(kind, key="1", **fields):
    return {"at": "2026-10-31T12:30:00Z", "type": kind, "repo": "r", "key": key, **fields}


class Pasted:
    """Keys waiting to be read, as curses hands them over."""

    def __init__(self, data):
        self.data = list(data)

    def getch(self):
        return self.data.pop(0) if self.data else curses.ERR

    def timeout(self, delay):
        pass


def texts(lines):
    return [line.text for line in lines]


def joined(lines):
    return "\n".join(texts(lines))


class LeadOnUsage(unittest.TestCase):
    NOW = datetime(2026, 11, 23, 12, tzinfo=UTC).timestamp()

    def test_the_usage_tab_shows_what_the_lead_agent_did_this_week(self):
        events = [
            {"at": "2026-11-23T10:00:00Z", "type": "spent", "step": "lead", "usd": 0.25, "key": "1"},
            {"at": "2026-11-23T10:00:01Z", "type": "lead_left", "suggest": "Merge them yourself.", "key": "DE-1"},
            {"at": "2026-11-22T09:00:00Z", "type": "lead_answered", "rule": "Profile: dev", "key": "DE-2"},
            {"at": "2026-11-01T09:00:00Z", "type": "lead_answered", "rule": "Old", "key": "DE-3"},
            {"at": "2026-11-23T11:00:00Z", "type": "lead_retried", "step": "qa", "why": "A test hung once.", "key": "DE-4"},
        ]
        text = joined(usage_view([], events, None, self.NOW))
        self.assertIn("This week 1 answered, 1 retried, 1 left for you   $0.25 today", text)
        self.assertIn("DE-4  retried qa: A test hung once.", text)
        self.assertIn("DE-1  left for you, suggests: Merge them yourself.", text)
        self.assertNotIn("DE-3", text)


class Names(unittest.TestCase):
    def test_a_stop_says_what_you_do_about_it(self):
        self.assertEqual((run(status="waiting").label, run(status="parked").label), ("decide", "fix"))


class Text(unittest.TestCase):
    def test_controls_never_reach_the_terminal(self):
        self.assertEqual(clean("a\x1b]0;x\x07b\nc‮"), "a ]0;x b c")

    def test_ages(self):
        self.assertEqual([ago(s) for s in (5, 120, 7200, 172800)], ["5s", "2m", "2h", "2d"])

    def test_a_cell_is_always_its_width_on_screen(self):
        self.assertEqual(cell("abc", 5), "abc  ")
        self.assertEqual(cell("abcdefgh", 5), "abcd…")
        self.assertEqual(columns(cell("日本語のタイトル", 7)), 7)
        self.assertEqual(cell("日本語", 4), "日… ")

    def test_a_dropped_run_opens_at_the_step_it_stopped(self):
        lines = texts(drill(run(status="done", landed="dropped", step=1), [], "", "", "/f", 80))
        self.assertTrue(any(t.startswith("◐ verify") for t in lines))

    def test_a_merge_order_shows_in_the_detail(self):
        lines = texts(drill(run(merge_after="DE-1 has built in both targets."), [], "", "", "/f", 80))
        self.assertIn("Merge only after: DE-1 has built in both targets.", lines)

    def test_a_dropped_run_shows_where_it_stopped(self):
        found = run(status="done", landed="dropped", step=1)
        self.assertEqual([stage_state(found, g)[0] for g in stage_groups(found.pipeline["steps"])][:2], ["●", "◐"])

    def test_the_step_strip_shows_where_a_run_is(self):
        marks = lambda found: [stage_state(found, g)[0] for g in stage_groups(found.pipeline["steps"])]  # noqa: E731
        self.assertEqual(marks(run(step=1))[:3], ["●", "◐", "○"])
        self.assertEqual(marks(run(status="done", step=3))[:3], ["●", "●", "●"])


class PullDetail(unittest.TestCase):
    def test_threads_and_comments_show_with_what_blocks_in_red(self):
        lines = pull(pr(discussion=[{"path": "a.py", "line": 6, "resolved": False, "said": [{"who": "sam", "text": "blocking: wrong tax\x1b[2J"}]}, {"path": "b.py", "line": None, "resolved": True, "said": [{"who": "sam", "text": "nit"}]}], comments=[{"who": "alex", "text": "Thanks"}]))
        text = texts(lines)
        self.assertIn("  a.py:6", text)
        self.assertIn("  b.py:outdated  resolved", text)
        blocking = next(line for line in lines if "wrong tax" in line.text)
        self.assertEqual(blocking.style, "red")
        self.assertNotIn("\x1b", blocking.text)
        self.assertIn("    alex: Thanks", text)

    def test_a_comment_keeps_its_own_lines_and_paths_stay_whole(self):
        review = "Needs a look\nNo open issues\n\n\n\n\nFile\nDescription\n\n\ndocs/\u200bhow-to/\u200brun.md\nExplains the tests."
        text = texts(pull(pr(comments=[{"who": "copilot", "text": review}, {"who": "alex", "text": "Thanks"}])))
        start = text.index("    copilot: Needs a look")
        self.assertEqual(text[start:], ["    copilot: Needs a look", "      No open issues", "", "      File", "      Description", "", "      docs/how-to/run.md", "      Explains the tests.", "", "    alex: Thanks"])

    def test_an_older_snapshot_shows_no_discussion(self):
        self.assertFalse(any("Threads" in t for t in texts(pull(pr()))))


class Deliveries(unittest.TestCase):
    def test_what_needs_you_comes_first(self):
        lines = deliveries([run("1"), run("2", "parked", reason="It broke"), run("3", "waiting", reason="Which API?")], [], lambda r: "Title", WIDE)
        self.assertEqual([line.run.key for line in lines if line.run], ["2", "3", "1"])
        self.assertIn("Needs you 2", joined(lines))

    def test_limits_show_on_one_line(self):
        self.assertIn("5h 40% (2h0m)", Line(usage_line({"5h": (40, 7200)}, None)).text)

    def test_limits_are_coloured_by_whether_they_last_until_the_reset(self):
        hour, day = 3600, 86400
        self.assertEqual(limit_style("5h", 50, hour / 4), "green")
        self.assertEqual(limit_style("7d", 50, 2 * day), "green")
        self.assertEqual(limit_style("5h", 50, 3.5 * hour), "yellow")
        self.assertEqual(limit_style("5h", 50, 4 * hour), "red")
        self.assertEqual(limit_style("7d", 50, 6 * day), "red")
        self.assertEqual(limit_style("5h", 100, 60), "red")
        self.assertEqual(limit_style("5h", 0, 0), "green")

    def test_the_machine_shows_when_it_can_be_read(self):
        found = {"cpu": 40, "cores": 8, "ram": 80, "memory": 31.4, "cpu_peak": 90, "ram_peak": 85}
        line = Line(usage_line({"5h": (58.0, 2880)}, found))
        self.assertEqual(line.text.split(), ["5h", "58%", "(48m)", "CPU", "40%", "of", "8", "RAM", "80%", "of", "31G"])

    def test_time_to_go_reads_like_claudes_status_line(self):
        self.assertEqual([to_go(s) for s in (300, 16740, 190000)], ["5m", "4h39m", "2d4h"])

    def test_all_is_well_is_quiet_and_only_trouble_has_colour(self):
        spans = usage_line({}, {"cpu": 40, "ram": 80})
        self.assertEqual([s.style for s in spans if "%" in s.text], ["", "yellow"])

    def test_the_usage_tab_leads_with_the_limits(self):
        now = datetime(2026, 11, 4, 23, 30).timestamp()
        rows = [{"at": now - 300 * n, "cpu": 1, "ram": 6, "five": 60 - n, "week": 30 - n / 10, "agents": 3} for n in range(60, -1, -1)]
        text = joined(usage_view(rows, [], None, now, WIDE, {"5h": (6.0, 4.6 * 3600), "7d": (24.0, (4 * 24 + 1) * 3600)}))
        self.assertLess(text.index("Limits"), text.index("Machine"))
        self.assertNotIn("Spend, last 7 days", text)
        self.assertIn("at this pace: 75% by the reset, lasts", text)
        self.assertIn("57% by the reset, lasts, 43% spare", text)
        self.assertIn("resets Thu 04:06 (4h36m)", text)
        self.assertIn("A full 5h window takes about 10% of the week.", text)
        self.assertIn("Room: the week has about 8 full 5h windows left", text)
        self.assertIn("Tip:  the week will have 43% to spare", text)

    def test_a_pace_that_runs_out_says_so_and_what_to_do(self):
        now = datetime(2026, 11, 4, 12).timestamp()
        text = joined(usage_view([], [], None, now, WIDE, {"5h": (50.0, 4 * 3600), "7d": (24.0, 4 * 86400)}))
        self.assertIn("runs out in 1h0m, 3h0m before the reset", text)
        self.assertIn("wait for that rather than slow down", text)

    def test_a_week_running_short_comes_first(self):
        now = datetime(2026, 11, 4, 12).timestamp()
        text = joined(usage_view([], [], None, now, WIDE, {"5h": (50.0, 4 * 3600), "7d": (90.0, 4 * 86400)}))
        self.assertIn("Tip:  the week runs out", text)

    def test_the_usage_tab_says_when_theres_nothing_yet(self):
        self.assertIn("No samples yet", joined(usage_view([], [], None, 1000.0)))

    def test_the_usage_tab_shows_machine_load_against_what_it_has(self):
        now = datetime(2026, 11, 2, 10, 30).timestamp()
        rows = [{"at": now - 600, "cpu": 61.0, "ram": 18.0, "five": 58, "week": 40, "agents": 4}, {"at": now - 300, "cpu": 20.0, "ram": 20.0, "five": 59, "week": 40, "agents": 1}]
        spent = [event("spent", step="ai-review", usd=1.5, model="claude-sonnet-5-5", tokens_in=12345, tokens_out=300) | {"at": datetime.fromtimestamp(now - 60, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")}]
        text = joined(usage_view(rows, spent, {"cores": 16, "memory": 47.0}, now, WIDE))
        self.assertIn("Machine: 16 cores, 47G of memory", text)
        self.assertRegex(text, r"3-4 +1 +█+░+ +18% 8G +█+░+ +61% 9.8 cores")
        self.assertIn("haven't strained WSL", text)
        self.assertRegex(text, r"Today +4 agents at once +12k tokens in, 300 out +\$1.50")
        self.assertIn("Most of this week's spend: claude-sonnet-5-5, on ai-review", text)

    def test_a_peak_near_the_ceiling_says_what_to_do(self):
        now = 10 * 86400.0
        text = joined(usage_view([{"at": now, "cpu": 20.0, "ram": 85.0, "agents": 9}], [], {"cores": 4, "memory": 8.0}, now, WIDE))
        self.assertIn("with 9+ agents open, RAM reached 85%. Give WSL more", text)

    def test_finished_runs_stay_a_day_newest_first_unless_configured(self):
        runs = [run(str(n), "done", landed="closed") for n in range(1, 8)]
        events = [{**event("landed", str(n)), "at": f"2026-10-0{n}T00:00:00Z"} for n in range(1, 8)]
        now = datetime(2026, 10, 7, 12, tzinfo=UTC).timestamp()
        self.assertEqual([line.run.key for line in deliveries(runs, events, lambda r: "", WIDE, now) if line.run], ["7"])
        self.assertEqual([line.run.key for line in deliveries(runs, events, lambda r: "", WIDE, now, keep_hours=72) if line.run], ["7", "6", "5"])

    def test_rows_stay_inside_the_width(self):
        lines = deliveries([run(reason="x" * 300, status="parked")], [], lambda r: "y" * 300, 120)
        self.assertLessEqual(max(columns(line.text) for line in lines if line.run), 120)

    def test_the_log_leaves_out_cost_lines_and_marks_trouble(self):
        lines = recent([event("spent", step="plan"), event("parked")], 10)
        self.assertEqual(lines[-1].style, "red")
        self.assertNotIn("spent", joined(lines))

    def test_the_latest_activity_comes_first(self):
        events = [event("claimed"), event("step", step="plan", state="done"), event("finished")]
        lines = texts(recent(events, 10))
        self.assertIn("finished", lines[-3])
        self.assertIn("claimed", lines[-1])

    def test_nothing_yet(self):
        self.assertIn("No tickets picked up yet.", joined(deliveries([], [], lambda r: "", WIDE)))


class Backlog(unittest.TestCase):
    snapshot = {"repos": {"r": {"polled_at": 1.0, "error": "", "items": [
        {"key": "1", "title": "New one", "url": "", "column": "new"},
        {"key": "2", "title": "Ready", "url": "", "column": "designed"},
        {"key": "3", "title": "Queued", "url": "", "column": "queued"},
        {"key": "4", "title": "Started", "url": "", "column": "queued"},
    ]}}}

    def test_counts_by_stage_and_leaves_out_started_tickets(self):
        lines = joined(backlog(self.snapshot, {}, lambda repo, key: key == "4", WIDE))
        self.assertIn("Queued 1", lines)
        self.assertIn("Planned 0", lines)
        self.assertNotIn("Started", lines)

    def test_a_wide_window_shows_columns_side_by_side(self):
        lines = texts(backlog(self.snapshot, {}, lambda repo, key: False, WIDE))
        self.assertTrue(any("r/1" in line and "r/2" in line for line in lines))

    def test_a_narrow_one_stacks_them(self):
        lines = texts(backlog(self.snapshot, {}, lambda repo, key: False, 60))
        self.assertFalse(any("r/1" in line and "r/2" in line for line in lines))
        self.assertTrue(any("r/2" in line and "Ready" in line for line in lines))

    def test_shows_why_a_queued_ticket_was_skipped(self):
        for width in (WIDE, 60):
            self.assertIn("skipped: last edited", joined(backlog(self.snapshot, {"r/3": "last edited by them"}, lambda repo, key: False, width)))

    def test_a_ticket_being_prepared_shows_what_it_needs_and_opens_the_run(self):
        talk = run("prep-2", preparing=True, your_turn=True)
        lines = backlog(self.snapshot, {}, lambda repo, key: False, WIDE, preparing={"r/2": talk})
        self.assertIn("decide", joined(lines))
        self.assertIn(("r", "prep-2"), [ref for line in lines for _, ref in refs(line)])

    def test_a_ticket_being_prepared_waits_on_the_backlog_tab(self):
        talk = run("prep-2", preparing=True, your_turn=True)
        self.assertEqual([w.tab for w in waiting([talk], [], lambda r: False, [])], ["Backlog"])

    def test_shows_a_failed_source(self):
        snapshot = {"repos": {"r": {"polled_at": 1.0, "error": "gh failed", "items": []}}}
        self.assertEqual(backlog(snapshot, {}, lambda repo, key: False)[0].style, "red")

    def test_says_so_before_the_first_poll(self):
        self.assertIn("Press r", backlog({}, {}, lambda repo, key: False)[0].text)

    def test_each_card_can_be_selected_wide_or_narrow(self):
        for width in (WIDE, 60):
            found = {ref for line in backlog(self.snapshot, {}, lambda repo, key: False, width) for _, ref in refs(line)}
            self.assertEqual(found, {("#ticket", f"r/{n}") for n in "1234"})

    def test_a_filter_keeps_matching_cards(self):
        lines = joined(backlog(self.snapshot, {}, lambda repo, key: False, WIDE, keep="read"))
        self.assertIn("Ready", lines)
        self.assertNotIn("New one", lines)


class Ages(unittest.TestCase):
    friday_five = datetime(2026, 11, 6, 17).timestamp()

    def stamp(self, at):
        return datetime.fromtimestamp(at, UTC).isoformat()

    def test_a_weekend_doesnt_count(self):
        monday_nine = datetime(2026, 11, 9, 9).timestamp()
        self.assertEqual(working(self.friday_five, monday_nine), 7200)
        self.assertEqual(stale(self.stamp(self.friday_five), monday_nine), "yellow")

    def test_amber_after_an_hour_and_red_after_a_working_day(self):
        monday_eight = datetime(2026, 11, 9, 8).timestamp()
        self.assertEqual(stale(self.stamp(monday_eight), monday_eight + 1800), "dim")
        self.assertEqual(stale(self.stamp(monday_eight), monday_eight + 3600), "yellow")
        self.assertEqual(stale(self.stamp(monday_eight), monday_eight + 10 * 3600), "red")

    def test_each_day_counts_its_own_hours(self):
        evenings = {"fri": (20, 23), "sat": (8, 23)}
        saturday_nine = datetime(2026, 11, 7, 9).timestamp()
        self.assertEqual(working(self.friday_five, saturday_nine, evenings), 4 * 3600)

    def test_red_after_the_average_of_your_days(self):
        hours = {"mon": (8, 10), "tue": (8, 14)}  # 4 hours on average
        monday_eight = datetime(2026, 11, 9, 8).timestamp()
        tuesday_nine = datetime(2026, 11, 10, 9).timestamp()
        self.assertEqual(stale(self.stamp(monday_eight), tuesday_nine, hours), "yellow")
        self.assertEqual(stale(self.stamp(monday_eight), tuesday_nine + 3600, hours), "red")

    def test_never_red_with_no_hours(self):
        self.assertEqual(stale(self.stamp(self.friday_five), self.friday_five + 20 * 86400, {}), "dim")

    def test_only_what_waits_on_you_is_coloured(self):
        start = datetime(2026, 11, 9, 8).timestamp()
        events = [{"type": "parked", "repo": "r", "key": k, "at": self.stamp(start)} for k in ("1", "2")]
        lines = [line for line in deliveries([run("1", "parked"), run("2")], events, lambda r: "", WIDE, start + 5 * 3600) if line.run]
        ages = {line.run.key: next(span.style for span in line.spans if span.text.strip() == "5h") for line in lines}
        self.assertEqual(ages, {"1": "yellow", "2": "dim"})

    def test_a_talk_leaves_the_wait_as_long_as_it_was(self):
        start = datetime(2026, 11, 9, 8).timestamp()
        events = [{"type": "parked", "repo": "r", "key": "1", "at": self.stamp(start)}, {"type": "intervened", "repo": "r", "key": "1", "at": self.stamp(start + 4 * 3600), "what": "talk", "step": "plan"}]
        stopped = run("1", "parked")
        for lines in (deliveries([stopped], events, lambda r: "", WIDE, start + 5 * 3600), now_view([stopped], [], lambda pr: None, lambda r: "", [], events, start + 5 * 3600, WIDE)):
            self.assertIn("5h", next(line for line in lines if line.run).text)
        self.assertEqual(waiting([stopped], [], lambda r: False, events)[0].since, self.stamp(start))
        self.assertEqual([line.text.split()[-1] for line in recent(events, 5)], ["parked"])

    def test_a_run_waiting_on_reviewers_names_you_as_its_author(self):
        line = next(line for line in deliveries([run(status="done", pr="u", opened=True)], [], lambda r: "", WIDE) if line.run)
        self.assertNotIn("reviewers", line.text)

    def test_a_run_row_shows_its_prs_ci(self):
        line = next(line for line in deliveries([run(pr="u")], [], lambda r: "", WIDE, ci=lambda url: "FAILURE") if line.run)
        self.assertEqual(line.spans[-1].style, "red")
        self.assertEqual(next(line for line in deliveries([run()], [], lambda r: "", WIDE) if line.run).spans[-1].text, " ")


class Drill(unittest.TestCase):
    def test_a_staged_timeline_starts_under_a_heading(self):
        staged = run(status="done", step=3, reviewing=True, pr="u")
        staged.pipeline = {"name": "x", "steps": [{"id": "qa", "kind": "command", "stage": "Test"}, {"id": "ai-review", "kind": "agent", "stage": "Review"}]}
        lines = texts(timeline(staged, [], ("/f/brief.md",), 100))
        self.assertTrue(lines[0].startswith(" PR   done"))

    def test_a_stage_whose_step_failed_says_so(self):
        staged = run(status="done", step=2, reviewing=True, pr="u")
        staged.pipeline = {"name": "x", "steps": [{"id": "qa", "kind": "command", "stage": "Test"}, {"id": "ai-review", "kind": "agent", "stage": "Review"}]}
        lines = texts(timeline(staged, [event("step", step="qa", state="done", verdict="FAILED")], (), 100))
        self.assertTrue(any(t.startswith(" Test   done with findings") for t in lines))

    def test_a_checked_verdict_is_solid_an_agents_hollow_and_yours_unmarked(self):
        staged = run(status="done", step=4)
        staged.pipeline = {"name": "x", "steps": [{"id": "qa", "kind": "command"}, {"id": "ai-review", "kind": "agent"}, {"id": "build", "kind": "agent"}, {"id": "approve", "kind": "gate"}]}
        done = [event("step", step=s, state="done", verdict=v) for s, v in (("qa", "PASS"), ("ai-review", "PASS"), ("build", ""), ("approve", "APPROVED"))]
        lines = texts(timeline(staged, done, (), 100))
        self.assertTrue(any("qa" in t and "◆ PASS" in t for t in lines))
        self.assertTrue(any("ai-review" in t and "◇ PASS" in t for t in lines))
        self.assertTrue(any("build" in t and "◆" not in t and "◇" not in t for t in lines))
        self.assertTrue(any("approve" in t and "APPROVED" in t and "◆" not in t and "◇" not in t for t in lines))

    def test_a_round_sent_back_shows_who_sent_it_and_why(self):
        started = event("step", step="plan", state="running")
        events = [started, event("sent_back", step="plan", by="verify", verdict="CHANGES_NEEDED"), started]
        lines = texts(timeline(run(step=0), events, (), 100))
        self.assertTrue(any("round 2" in t and "← verify CHANGES_NEEDED" in t for t in lines))
        self.assertFalse(any("round 1" in t for t in lines))

    def test_shows_each_steps_rounds_verdict_and_clock_time(self):
        spent = {"minutes": 2.0, "usd": 0.5}
        started = event("step", step="verify", state="running", at="2026-10-31T12:02:00Z")
        events = [event("step", step="plan", state="running", at="2026-10-31T12:00:00Z"), event("spent", step="plan", **spent, at="2026-10-31T12:02:00Z"), event("step", step="plan", state="done", verdict="", at="2026-10-31T12:02:00Z"), started, started, event("spent", step="verify", **spent), event("step", step="verify", state="done", verdict="PASS", at="2026-10-31T12:10:00Z")]
        lines = texts(drill(run(step=2), events, "Title", "", "/files", 100))
        self.assertTrue(any("plan" in t and "×" not in t and "2m" in t and "$" not in t for t in lines))
        self.assertTrue(any("verify" in t and "2×" in t and "PASS" in t and "8m" in t and "$" not in t for t in lines))
        self.assertTrue(any(t.startswith("◐ pr") for t in lines))

    def test_a_gate_waiting_on_you_counts_up(self):
        gated = run(step=1, status="waiting")
        gated.pipeline = {"name": "x", "steps": [{"id": "plan", "kind": "agent"}, {"id": "approve", "kind": "gate"}]}
        done = [event("step", step="plan", state="running", at="2026-10-31T12:00:00Z"), event("step", step="plan", state="done", at="2026-10-31T12:05:00Z")]
        now = datetime.fromisoformat("2026-10-31T15:05:00Z").timestamp()
        lines = texts(timeline(gated, done, (), 100, now=now))
        self.assertTrue(any("approve" in t and "waited 3h" in t for t in lines))

    def test_steps_behind_the_run_are_done_even_without_events(self):
        self.assertTrue(any(t.strip().startswith("● plan") for t in texts(drill(run(step=1), [], "", "", "/f", 80))))

    def test_steps_are_grouped_by_stage_when_the_pipeline_names_them(self):
        steps = [{"id": "a", "kind": "agent", "stage": "Build"}, {"id": "b", "kind": "agent", "stage": "Build"}, {"id": "c", "kind": "agent", "stage": "Test"}, {"id": "d", "kind": "agent"}]
        staged = run()
        staged.pipeline = {"name": "x", "steps": steps}
        lines = texts(drill(staged, [], "", "", "/f", 80))
        heads = [i for i, t in enumerate(lines) if t.startswith(" Build ")]
        self.assertEqual(len(heads), 1)
        self.assertLess(heads[0], next(i for i, t in enumerate(lines) if t.startswith(" Test ")))
        self.assertTrue(lines[heads[0] + 1].startswith(" ├ "))
        self.assertTrue(lines[heads[0] + 2].startswith(" └ "))
        self.assertEqual(lines[heads[0] + 3], "")

    def test_rows_under_a_step_follow_the_tree(self):
        steps = [{"id": "a", "kind": "agent", "prompt": "implement.md", "stage": "Build"}, {"id": "b", "kind": "agent", "prompt": "ai-review.md", "stage": "Build"}]
        staged = run(step=0, status="parked")
        staged.pipeline = {"name": "x", "steps": steps}
        lines = texts(drill(staged, [], "", "", "/f", 90, ("/f/a.md", "/f/notes.json", "/f/brief.md"), ("a.md", "## Findings\n- Broken\n")))
        self.assertTrue(any(t.startswith(" │   ┌ Findings") for t in lines))
        last = next(t for t in lines if "notes.json" in t)
        self.assertTrue(last.startswith("     "))
        self.assertNotIn("│", last)

    def test_a_flat_pipeline_has_no_tree(self):
        where = texts(drill(run(), [], "", "", "/f", 80))
        self.assertFalse(any(t.startswith(("│", "├", "└")) for t in where))

    def test_a_stage_shows_its_status_and_total(self):
        steps = [{"id": "a", "kind": "agent", "stage": "Build"}, {"id": "b", "kind": "agent", "stage": "Build"}, {"id": "c", "kind": "agent", "stage": "Test"}]
        staged = run(step=2, status="parked")
        staged.pipeline = {"name": "x", "steps": steps}
        spent = [event("claimed", at="2026-10-31T12:00:00Z"), event("step", step="a", state="done", at="2026-10-31T12:01:00Z"), event("spent", step="a", minutes=1.0, usd=0.1), event("step", step="b", state="done", at="2026-10-31T12:03:00Z"), event("spent", step="b", minutes=2.0, usd=0.2, at="2026-10-31T12:03:00Z")]
        lines = drill(staged, spent, "", "", "/f", 80)
        build = next(line for line in lines if line.text.startswith(" Build "))
        test = next(line for line in lines if line.text.startswith(" Test "))
        self.assertEqual(build.text, " Build   done   3m  $0.30")
        self.assertEqual((build.spans[0].style, test.spans[0].style), ("on-green", "on-red"))
        self.assertIn("fix", test.text)

    def test_a_pipeline_without_stages_shows_plain_steps(self):
        lines = texts(drill(run(), [], "", "", "/f", 80))
        self.assertNotIn("Build", lines)
        self.assertTrue(any(t.startswith("○ ") or t.startswith("◐ ") for t in lines))

    def test_a_stopped_run_says_why_and_what_next(self):
        lines = texts(drill(run(status="parked", reason="word " * 40), [], "", "workshop resume 1", "/f", 40))
        self.assertTrue(all(len(t) <= 40 for t in lines[2:6]))
        self.assertIn("Then: workshop resume 1", lines)

    def test_long_text_wraps_rather_than_cuts(self):
        lines = drill(run(pr="https://github.com/o/r/pull/" + "1" * 80), [], "A very long title " * 8, "", "/f", 40)
        self.assertTrue(all(columns(line.text) <= 40 for line in lines[:8]))
        self.assertIn("A very long title", joined(lines))
        self.assertEqual(joined(lines[:9]).count("title"), 8)

    def test_a_stopped_step_shows_its_report(self):
        lines = drill(run(status="parked"), [], "", "", "/f", 80, stopped=("verify.md", "## Needs you\nIs this right?"))
        self.assertIn("Is this right?", joined(lines[:6]))

    report = "# Review\n\n## Findings\n- Nothing was built.\n\n## Needs you\n- Is an empty change right?\n\nVERDICT: CHANGES_NEEDED\n"

    def stopped_view(self, **fields):
        return drill(run(status="parked", step=1, reason="Ran out of rounds", **fields), [], "T", "", "/f", 90, ("/f/verify.md", "/f/verify-1.md", "/f/verify-2.md", "/f/brief.md"), ("verify.md", self.report))

    def test_needs_you_comes_before_the_steps(self):
        where = texts(self.stopped_view())
        self.assertLess(where.index("  - Is an empty change right?"), where.index("─ Workflow " + "─" * 77))

    def test_subheadings_stay_in_their_section(self):
        text = "## Findings\n### Critical\n- Broken\n## Needs you\n- Decide\n"
        self.assertIn("Broken", joined(drill(run(status="parked", step=1), [], "", "", "/f", 90, ("/f/verify.md",), ("verify.md", text))))

    def test_a_narrow_panel_keeps_the_report_in_view(self):
        row = next(line for line in self.stopped_view_at(56) if line.text.startswith("◐ verify"))
        self.assertLessEqual(columns(row.text), 56)
        self.assertIn("+2 older", row.text)

    def stopped_view_at(self, width):
        return drill(run(status="parked", step=1, reason="R"), [], "T", "", "/f", width, ("/f/verify.md", "/f/verify-1.md", "/f/verify-2.md"), ("verify.md", self.report))

    def test_a_report_without_needs_you_falls_back_to_the_reason(self):
        lines = drill(run(status="parked", reason="Timed out"), [], "", "", "/f", 80, stopped=("plan.md", "No headings here"))
        self.assertIn("  Timed out", texts(lines))

    def test_nothing_under_needs_you_counts_as_empty(self):
        text = "## Needs you\nNothing.\n"
        self.assertIn("  Timed out", texts(drill(run(status="parked", reason="Timed out"), [], "", "", "/f", 80, stopped=("plan.md", text))))

    def test_the_stopped_step_shows_findings_in_place(self):
        where = texts(self.stopped_view())
        self.assertLess(next(i for i, t in enumerate(where) if t.startswith("◐ verify")), next(i for i, t in enumerate(where) if "Nothing was built" in t))

    def test_a_step_shows_its_latest_report_and_hides_earlier_rounds(self):
        row = next(line for line in self.stopped_view() if line.text.startswith("◐ verify"))
        self.assertEqual(row.path, "/f/verify.md")
        self.assertIn("+2 older", row.text)
        self.assertNotIn("verify-1.md", joined(self.stopped_view()))

    def test_the_report_to_read_first_is_marked(self):
        row = next(line for line in self.stopped_view() if line.text.startswith("◐ verify"))
        self.assertIn("▸ verify.md", row.text)

    def test_older_rounds_name_their_round(self):
        lines = drill(run(status="parked", step=1), [], "", "", "/f", 90, ("/f/verify.md", "/f/verify-2.md"), earlier=True)
        self.assertIn("round 2", next(line.text for line in lines if "verify-2.md" in line.text))

    def test_ticket_files_say_what_they_are(self):
        self.assertIn("ticket", joined(self.stopped_view()))

    def test_a_dropped_run_still_shows_why_it_stopped(self):
        lines = drill(run(status="done", landed="dropped", step=1), [], "", "", "/f", 90, ("/f/verify.md",), ("verify.md", self.report))
        self.assertIn("Nothing was built", joined(lines))

    def test_earlier_rounds_expand_newest_first(self):
        lines = drill(run(status="parked", step=1), [], "", "", "/f", 90, ("/f/verify.md", "/f/verify-1.md", "/f/verify-2.md"), earlier=True)
        rows = [line.path for line in lines if line.path]
        self.assertEqual(rows, ["/f/verify.md", "/f/verify-2.md", "/f/verify-1.md"])

    def test_the_ticket_leads_the_steps_and_notes_sit_under_the_last_agent(self):
        where = texts(self.stopped_view_with_notes())
        ticket = next(i for i, t in enumerate(where) if "brief.md" in t)
        note = next(i for i, t in enumerate(where) if "notes.json" in t)
        self.assertTrue(where[ticket].lstrip("● ").startswith("ticket"))
        self.assertLess(ticket, next(i for i, t in enumerate(where) if t.startswith("◐ verify")))
        self.assertGreater(note, next(i for i, t in enumerate(where) if t.startswith("◐ verify")))
        self.assertFalse(any("Ticket and notes" in t for t in where))

    def stopped_view_with_notes(self):
        return drill(run(status="parked", step=1), [], "T", "", "/f", 90, ("/f/verify.md", "/f/notes.json", "/f/brief.md"), ("verify.md", self.report))

    def test_a_ticket_stage_heads_the_ticket_and_counts_in_the_strip(self):
        staged = run(status="done", step=3)
        staged.pipeline = {**PIPELINE, "ticket_stage": "Intake"}
        where = texts(drill(staged, [], "T", "", "/f", 90, ("/f/brief.md",)))
        self.assertTrue(any(t.startswith(" Intake   done") for t in where))


    def test_each_file_sits_with_the_step_that_wrote_it(self):
        done = run(status="done", step=3)
        events = [event("step", step="plan", state="running"), event("answered", step="plan"), event("step", step="verify", state="running")]
        files = ("/f/brief.md", "/f/answers.md", "/f/rework-plan.md")
        where = texts(drill(done, events, "T", "", "/f", 90, files))
        at = lambda name: next(i for i, t in enumerate(where) if name in t)  # noqa: E731
        plan, verify, pr = (next(i for i, t in enumerate(where) if t.lstrip("●◐○✗ ").startswith(step)) for step in ("plan", "verify", "pr"))
        self.assertLess(at("brief.md"), plan)
        self.assertTrue(plan < at("answers.md") < verify)
        self.assertGreater(at("rework-plan.md"), pr)

    def test_unpriced_cost_is_labelled(self):
        self.assertIn("unpriced", joined(drill(run(), [event("spent", step="plan", minutes=1.0, usd=None)], "", "", "/f", 80)))


def pr(url="u", move="you", mine=False, state="needs review", **fields):
    return {"repo": "r", "number": 7, "title": "A change", "url": url, "author": "them", "mine": mine, "move": move, "state": state, "checks": "SUCCESS", "threads": 0, "reviews": {}, "waiting_on": [], "beaten": [], "updated": "2026-11-01T10:00:00Z", **fields}


class WatchNote(unittest.TestCase):
    URL = "https://github.com/o/r/pull/7"

    def board(self, *events):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = Store(Path(tmp.name))
        runs = [run("7", "done", pr=self.URL), run("ci-7", "done", pr=self.URL, fixing=True, landed="green"), run("conflict-7", "done", pr=self.URL, fixing=True, resolving=True, landed="green"), run("ci-8", "done", pr="other", fixing=True, landed="green")]
        for found in runs:
            store.save(found)
        for key, fields in events:
            store.event(run(key), "pushed", **fields)
        engine = mock.Mock(store=store, **{"handover.return_value": "", "reviewable.return_value": False})
        board = Board(engine, {"repos": {}}, lambda: 500.0)
        board.reload()
        return texts(board.pull_context(pr(self.URL, mine=True), WIDE))

    def test_each_fixs_push_shows_on_the_pr_with_how_to_undo_it_newest_first(self):
        text = self.board(
            ("ci-7", {"issue": "ci", "commit": "a" * 40, "undo": ["git revert aaa"]}),
            ("conflict-7", {"issue": "conflict", "commit": "b" * 40, "undo": ["git revert bbb", "git revert -m 1 ccc"]}),
            ("ci-8", {"issue": "ci", "commit": "d" * 40, "undo": ["git revert ddd"]}),
        )
        start = next(i for i, line in enumerate(text) if line.startswith("─ Watch "))
        found = text[start + 1 : start + 6]
        self.assertIn("pushed a conflict fix, merging the base, bbbbbbbbbbbb", found[0])
        self.assertEqual(found[1:3], ["    git revert bbb", "    git revert -m 1 ccc"])
        self.assertIn("pushed a CI fix, aaaaaaaaaaaa", found[3])
        self.assertEqual(found[4], "    git revert aaa")
        self.assertNotIn("ddd", " ".join(text))

    def test_a_pr_nothing_was_fixed_on_has_no_watch_section(self):
        self.assertFalse(any("Watch" in line for line in self.board(("7", {}))))


class Operate(unittest.TestCase):
    def test_sweeps_say_when_they_ran_and_when_they_run_next(self):
        row = {"repo": "r", "sweep": "docs", "cadence": "weekly", "every": 7 * 86400, "last": 1000.0}
        text = joined(operations([], [], lambda r: "", [row], 1000.0 + 86400, WIDE))
        self.assertIn("ran 1d ago", text)
        self.assertIn("next in 6d0h", text)

    def test_a_sweep_never_run_is_due(self):
        row = {"repo": "r", "sweep": "docs", "cadence": "weekly", "every": 7 * 86400, "last": 0}
        self.assertRegex(joined(operations([], [], lambda r: "", [row], 5000.0, WIDE)), "not run yet +due")

    def test_a_manual_sweep_has_no_next(self):
        row = {"repo": "r", "sweep": "docs", "cadence": "manual", "every": 0, "last": 1000.0, "going": False}
        text = joined(operations([], [], lambda r: "", [row], 5000.0, WIDE))
        self.assertIn("by hand", text)
        self.assertNotIn("due", text)

    def test_a_sweep_going_says_so(self):
        row = {"repo": "r", "sweep": "docs", "cadence": "weekly", "every": 7 * 86400, "last": 1000.0, "going": True}
        self.assertIn("running now", joined(operations([], [], lambda r: "", [row], 5000.0, WIDE)))

    def test_a_sweep_row_can_be_selected(self):
        row = {"repo": "r", "sweep": "docs", "cadence": "weekly", "every": 7 * 86400, "last": 0}
        self.assertIn(("#sweep", "r/docs"), [ref for line in operations([], [], lambda r: "", [row], 5000.0, WIDE) for _, ref in refs(line)])

    def test_no_sweeps_says_how_to_add_them(self):
        self.assertIn("None scheduled", joined(operations([], [], lambda r: "", [], 1.0, WIDE)))


class PRs(unittest.TestCase):
    def rows(self, *items):
        return [line for line in pulls({"prs": {"polled_at": 1.0, "error": "", "items": list(items)}}, WIDE) if line.pr]

    def test_every_row_names_its_author_not_who_it_waits_on(self):
        line = self.rows(pr("a", "others", True, waiting_on=["sam"]))[0]
        self.assertIn(" you ", line.text)
        self.assertNotIn("sam", line.text)
        self.assertNotIn("reviewers", line.text)

    def test_merged_prs_stay_a_day_newest_first(self):
        now = datetime(2026, 11, 2, 12, tzinfo=UTC).timestamp()
        items = [pr(f"m{n}", "done", True, state="merged", updated=f"2026-11-0{n}T10:00:00Z") for n in (1, 2)] + [pr("old", "done", True, state="merged", updated="2026-10-30T10:00:00Z")]
        found = lambda hours: [line.pr["url"] for line in pulls({"prs": {"polled_at": 1.0, "error": "", "items": items}}, WIDE, now=now, keep_hours=hours) if line.pr]  # noqa: E731
        self.assertEqual(found(24), ["m2"])
        self.assertEqual(found(72), ["m2", "m1"])

    def test_groups_by_whose_move_it_is(self):
        lines = pulls({"prs": {"polled_at": 1.0, "error": "", "items": [pr("a", "others", True), pr("b"), pr("c", "done", True)]}}, WIDE)
        self.assertEqual([line.pr["url"] for line in lines if line.pr], ["b", "a", "c"])
        self.assertIn("Needs you 1", joined(lines))

    def test_a_row_says_whose_it_is(self):
        mine, theirs = self.rows(pr("a", mine=True, state="approved"), pr("b"))
        self.assertEqual((mine.text[1], theirs.text[1]), ("⌕", "⌕"))
        self.assertEqual(next(span for span in mine.spans if "you" in span.text.split()).style, mine.spans[1].style)
        self.assertEqual(next(span for span in theirs.spans if "them" in span.text).style, theirs.spans[1].style)
        self.assertNotEqual(mine.spans[1].style, theirs.spans[1].style)

    def test_a_row_is_mark_status_pr_title_author_ci(self):
        row = self.rows(pr(state="comments to address", mine=True))[0]
        self.assertRegex(row.text, r"^ ⌕ respond    r#7 A change +you +0s ●$")
        self.assertEqual(columns(row.text), WIDE - 2)

    def test_a_narrow_row_drops_who_before_the_title(self):
        long = pr(title="T" * 90, repo="herdr-workbench", number=125, author="artislismanis-ai")
        row = next(line for line in pulls({"prs": {"error": "", "items": [long]}}, 84) if line.pr)
        self.assertIn("herdr-workbench#125", row.text)
        self.assertNotIn("artislismanis-ai", row.text)
        self.assertIn("T" * 30, row.text)
        self.assertEqual(columns(row.text), 82)
        self.assertIn("artislismanis-ai", next(line for line in pulls({"prs": {"error": "", "items": [long]}}, WIDE) if line.pr).text)

    def test_the_title_gives_way_before_the_ci_dot(self):
        long = pr(repo="herdr-workbench", number=125, author="artislismanis-ai")
        row = next(line for line in pulls({"prs": {"error": "", "items": [long]}}, 71) if line.pr)
        self.assertEqual(columns(row.text), 69)

    def test_away_from_you_a_pr_is_waiting_or_how_it_ended(self):
        for state in ("needs review", "changes requested", "re-review requested", "approved"):
            self.assertEqual(pull_status(pr(state=state, move="others"), None)[0], "waiting")
        self.assertEqual(pull_status(pr(state="merged", move="done"), None)[0], "merged")
        self.assertEqual(pull_status(pr(state="closed", move="done"), None)[0], "closed")

    def test_every_run_says_one_of_the_words(self):
        for found in (run(status="running"), run(status="parked"), run(status="waiting"), run(status="done", pr="u"), run(status="done", pr="u", landed="merged"), run(status="done", pr="u", landed="merged", deployed="prod"), run(status="done", landed="dropped"), run(status="done", pr="u", reviewing=True, reviewed="a", posted="a")):
            self.assertIn(doing(found), WORDS)
        self.assertEqual(doing(run(status="done", pr="u", landed="merged", deployed="prod")), "done")
        self.assertEqual(doing(run(status="done", pr="u", deployed="preprod")), "preprod")
        self.assertEqual(doing(run(status="running", pr="u", deployed="preprod")), "working")
        self.assertEqual(doing(run(status="running", pr="u", deployed="preprod", wake_at=9.0)), "waiting")
        self.assertEqual(doing(run(status="done", pr="u", opened=True)), "waiting")

    def test_waiting_on_you_says_what_you_do_next(self):
        moves = {("needs review", False): "review", ("re-review requested", False): "review", ("changes requested", True): "respond", ("re-review", True): "respond", ("checks failing", True): "fix", ("approved", True): "merge"}
        for (state, mine), word in moves.items():
            self.assertEqual(pull_status(pr(state=state, mine=mine), None)[0], word)

    def test_every_status_of_yours_under_needs_you_says_what_next(self):
        for state in ("changes requested", "comments to address", "checks failing", "re-review", "approved"):
            self.assertIn("▌ Next", joined(pull_story(pr(mine=True, state=state), None, "", "", "", [], WIDE)))

    def test_needs_you_is_in_the_order_to_clear_it(self):
        items = [pr("new"), pr("theirs", state="re-review"), pr("feedback", mine=True, state="changes requested"), pr("ask", mine=True, state="re-review"), pr("merge", mine=True, state="approved"), pr("old", updated="2026-10-01T10:00:00Z"), pr("stopped"), pr("waits"), pr("draft")]
        runs = {"stopped": run("pr-1", "parked", pr="stopped", reviewing=True), "waits": run("pr-2", "waiting", pr="waits", reviewing=True), "draft": run("pr-3", "done", pr="draft", reviewing=True)}
        lines = pulls({"prs": {"error": "", "items": items}}, WIDE, lambda p: runs.get(p["url"]))
        self.assertEqual([line.pr["url"] for line in lines if line.pr], ["stopped", "waits", "draft", "merge", "feedback", "ask", "old", "new", "theirs"])
        self.assertEqual([line.text.split()[1] for line in lines if line.pr], ["fix", "decide", "check", "merge", "respond", "respond", "review", "review", "review"])

    def test_delivery_needs_you_goes_the_same_way(self):
        rows = [line.run.key for line in deliveries([run("1", "done", pr="u"), run("2", "waiting"), run("3", "parked")], [], lambda r: "", WIDE) if line.run]
        self.assertEqual(rows, ["3", "2", "1"])

    def test_the_pile_counts_what_needs_you_once(self):
        runs = [run("pr-7", "done", pr="u", reviewing=True), run("9", "parked"), run("8")]
        items = [pr("u"), pr("v"), pr("w", "others"), pr("x", state="draft")]
        self.assertEqual(full_pile(runs, items, 3), "3 waiting on you")
        self.assertEqual(full_pile(runs, items, 4), "")
        self.assertEqual(full_pile(runs, items, 0), "")

    def test_the_ci_dot_goes_by_the_checks(self):
        dots = {"SUCCESS": "green", "FAILURE": "red", "ERROR": "red", "PENDING": "yellow", "EXPECTED": "yellow", "": "dim"}
        for checks, style in dots.items():
            self.assertEqual(self.rows(pr(checks=checks))[0].spans[-1], Span("●", style))

    def test_a_status_keeps_its_colour_when_ci_fails(self):
        self.assertEqual(pull_status(pr(state="checks failing", mine=True, checks="FAILURE"), None)[1], "yellow")

    def test_the_detail_gives_the_reason_beside_the_word(self):
        comments = pull(pr(state="comments to address", mine=True, checks=""), WIDE)
        self.assertIn(" respond    comments to address   no CI", joined(comments))
        failing = pull(pr(state="checks failing", mine=True, checks="FAILURE"), WIDE)
        self.assertIn(" fix    CI failing", joined(failing))
        self.assertNotIn(" re-review    re-review", joined(pull(pr(state="re-review"), WIDE)))

    def test_the_detail_keeps_status_author_and_reviewer_apart(self):
        lines = pull(pr(state="you approved", move="others", reviews={"me": "APPROVED"}, me="me"), WIDE)
        text = joined(lines)
        self.assertIn("Author: them", text)
        self.assertIn(" waiting    you approved", text)
        self.assertIn("you: approved", text)

    def test_someone_getting_there_first_stands_out(self):
        row = self.rows(pr(beaten=["sam"]))[0]
        self.assertEqual(next(span for span in row.spans if "A change" in span.text).style, "yellow")
        self.assertEqual(self.rows(pr())[0].spans[4].style, "")
        self.assertIn("reviewed by sam", joined(pull(pr(beaten=["sam"]), WIDE)))

    def test_a_used_up_limit_reads_as_a_wait_not_a_failure(self):
        lines = pulls({"prs": {"error": "API rate limit already exceeded", "items": []}})
        self.assertIn("hourly limit", lines[0].text)
        self.assertEqual(lines[0].style, "yellow")

    def test_shows_a_failed_poll_and_a_first_run(self):
        self.assertEqual(pulls({"prs": {"error": "gh failed", "items": []}})[0].style, "red")
        self.assertIn("Press r", pulls({})[0].text)

    def test_a_review_at_work_shows_with_agents(self):
        lines = pulls({"prs": {"error": "", "items": [pr()]}}, WIDE, lambda p: run("pr-7", pr="u", reviewing=True))
        self.assertIn("With agents 1", joined(lines))
        self.assertIn("working", next(line for line in lines if line.pr).text)

    def test_a_finished_review_needs_you(self):
        lines = pulls({"prs": {"error": "", "items": [pr(move="others")]}}, WIDE, lambda p: run("pr-7", "done", pr="u", reviewing=True))
        self.assertIn("Needs you 1", joined(lines))
        self.assertIn("check", next(line for line in lines if line.pr).text)

    def test_a_posted_review_goes_by_whose_move_it_is(self):
        posted = run("pr-7", "done", pr="u", reviewing=True, reviewed="abc", posted="abc")
        self.assertIn("With people 1", joined(pulls({"prs": {"error": "", "items": [pr(move="others", state="waiting for fixes")]}}, WIDE, lambda p: posted)))
        self.assertIn("waiting", next(line for line in pulls({"prs": {"error": "", "items": [pr(move="others", state="waiting for fixes")]}}, WIDE, lambda p: posted) if line.pr).text)

    def test_the_detail_leads_with_the_next_move_then_the_briefing(self):
        done = run("pr-7", "done", pr="u", reviewing=True)
        text = joined(pull(pr(), WIDE, pull_story(pr(), done, "AI: approve, 1 note(s)", "Intent: tidy up", "", [], WIDE)))
        self.assertLess(text.index("AI: approve, 1 note(s). g opens it in hunk"), text.index("Intent: tidy up"))
        self.assertLess(text.index("Intent: tidy up"), text.index("Reviews"))

    def test_a_run_of_one_stage_shows_the_whole_journey(self):
        steps = [{"id": name, "stage": name.title(), "kind": "agent"} for name in ("requirements", "design", "queue")]
        talk = run("prep-7", "done", landed="designed", step=2, until=2)
        talk.pipeline = {"name": "prepare", "steps": steps}
        files = ("/x/brief.md", "/x/requirements.md", "/x/design.md")
        lines = [line.text for line in timeline(talk, [], files, WIDE)]
        text = "\n".join(lines)
        self.assertLess(text.index("Requirements"), text.index("requirements.md"))
        self.assertLess(text.index("Design"), text.index("design.md"))
        self.assertIn("not started", next(line for line in lines if "Queue" in line))
        self.assertIn("●", next(line for line in lines if "requirements.md" in line))
        self.assertIn("○", next(line for line in lines if "queue" in line and "Queue" not in line))

    def test_a_sweep_says_what_it_left_alone_on_its_row_and_detail(self):
        left = "Close 116, Say goodbye: it has a run, waiting."
        found = run("sweep-docs-1", "done", sweeping="docs", landed="swept", left_alone=[left])
        row = run_item(found, "docs sweep", "")
        self.assertEqual((row.title, row.tone), ("docs sweep, left 1 alone", "yellow"))
        self.assertIn(f"Left alone: {left}", joined(drill(found, [], "docs sweep", "", "", WIDE)))

    def test_a_sweep_that_left_nothing_alone_looks_as_before(self):
        found = run("sweep-docs-1", "done", sweeping="docs", landed="swept")
        row = run_item(found, "docs sweep", "")
        self.assertEqual((row.title, row.tone), ("docs sweep", ""))
        self.assertNotIn("Left alone", joined(drill(found, [], "docs sweep", "", "", WIDE)))

    def test_a_review_starts_from_its_pr_and_a_sweep_from_its_brief(self):
        steps = [{"id": "look", "kind": "agent"}]
        for fields, word in (({"reviewing": True}, "PR"), ({"sweeping": "docs"}, "brief")):
            found = run("x", "done", **fields)
            found.pipeline = {"name": "x", "steps": steps}
            self.assertIn(word, joined(timeline(found, [], ("/x/brief.md",), WIDE)))

    def test_every_file_with_the_ticket_says_what_it_is(self):
        draft = run("7", "done")
        draft.pipeline = {"name": "x", "steps": [{"id": "look", "kind": "agent"}]}
        rows = [line.text for line in timeline(draft, [], ("/x/brief.md", "/x/answers.md"), WIDE) if ".md" in line.text]
        self.assertIn("ticket", rows[0])
        self.assertIn("your answers", rows[1])

    def test_queued_tickets_show_first_to_go_at_the_top(self):
        items = [{"key": key, "title": key, "column": "queued"} for key in ("1", "2")]
        lines = backlog({"repos": {"r": {"error": "", "items": items}}}, {}, lambda repo, key: False, 60, lambda repo, key: -int(key))
        rows = [line.text for line in lines if line.text.strip().startswith("r/")]
        self.assertIn("r/2", rows[0])

    def test_usage_keeps_totals_and_has_no_hourly_table(self):
        now = datetime(2026, 11, 2, 10, 30).timestamp()
        text = joined(usage_view([{"at": now - 60, "cpu": 1.0, "ram": 1.0, "five": 1, "agents": 1}], [], None, now))
        self.assertIn("Totals", text)
        self.assertNotIn("Each of the last 24 hours", text)

    def test_draft_replies_sit_under_the_step_that_wrote_them(self):
        steps = [{"id": "reply", "stage": "Review", "kind": "agent", "prompt": "reply-pr.md", "output": "reply.md"}]
        draft = run("reply-7", "done")
        draft.pipeline = {"name": "reply", "steps": steps}
        lines = [line.text for line in timeline(draft, [], ("/x/reply.md", "/x/replies.json", "/x/brief.md"), WIDE)]
        self.assertLess(next(i for i, text in enumerate(lines) if "reply.md" in text), next(i for i, text in enumerate(lines) if "replies.json" in text))
        self.assertIn("draft replies", next(text for text in lines if "replies.json" in text))

    def test_a_rounds_files_stay_together_under_its_step(self):
        draft = run("reply-7", "done")
        draft.pipeline = {"name": "reply", "steps": [{"id": "reply", "stage": "Review", "kind": "agent", "prompt": "reply-pr.md", "output": "reply.md"}]}
        files = ("/x/brief.md", "/x/reply.md", "/x/replies.json", "/x/reply-1.md", "/x/replies-1.json")
        shut = [line.text for line in timeline(draft, [], files, WIDE)]
        self.assertIn("+1 older", joined(timeline(draft, [], files, WIDE)))
        self.assertFalse([text for text in shut if "-1." in text])
        lines = [line.text for line in timeline(draft, [], files, WIDE, earlier=True)]
        order = [next(i for i, text in enumerate(lines) if name in text) for name in ("brief.md", "reply.md", "replies.json", "reply-1.md", "replies-1.json")]
        self.assertEqual(order, sorted(order))
        self.assertIn("round 1", next(text for text in lines if "reply-1.md" in text))
        self.assertIn("draft replies", next(text for text in lines if "replies-1.json" in text))

    def test_a_step_of_your_own_after_the_review_leaves_its_notes_with_it(self):
        done = run("7", "done")
        done.pipeline = {"name": "x", "steps": [{"id": "ai-review", "kind": "agent", "prompt": "ai-review.md"}, {"id": "security", "kind": "agent", "prompt": "security.md"}]}
        lines = [line.text for line in timeline(done, [], ("/x/ai-review.md", "/x/notes.json", "/x/security.md"), WIDE)]
        self.assertLess(next(i for i, text in enumerate(lines) if "notes.json" in text), next(i for i, text in enumerate(lines) if "security.md" in text))

    def test_replies_show_before_they_go(self):
        draft = run("reply-7", "done", pr="u", replying=True)
        story = joined(pull_story(pr(mine=True, state="changes requested"), draft, "", "", "", [], WIDE, [{"comment": 3, "about": "total.py:3", "reply": "Now adds b.", "fixed": True}, {"comment": None, "reply": "> Why?\nBecause."}]))
        self.assertIn("Replies to post", story)
        self.assertIn("On total.py:3, with the commit", story)
        self.assertIn("On the PR", story)
        self.assertIn("tell it what to change", story)

    def test_fixed_says_who_is_holding_it_and_what_a_does(self):
        sent = run("reply-7", "done", pr="u", replying=True, replied=True)
        text = joined(pull_story(pr(mine=True, state="re-review", reviews={"sam": "CHANGES_REQUESTED"}), sent, "", "", "", [], WIDE))
        self.assertIn("a asks for another look", text)

    def test_someone_elses_re_review_isnt_yours_to_ask_for(self):
        self.assertNotIn("another look", joined(pull_story(pr(state="re-review"), None, "", "", "", [], WIDE)))

    def test_a_pr_with_no_run_says_how_to_start(self):
        self.assertIn("a starts the AI review", joined(pull_story(pr(), None, "", "", "", [], WIDE)))

    def test_the_detail_wraps_a_long_title_and_url(self):
        lines = pull(pr(url="https://x.test/" + "a" * 80, title="Long words here " * 10), 40)
        self.assertTrue(all(columns(line.text) <= 40 for line in lines))
        self.assertEqual(joined(lines).count("words"), 10)
        self.assertIn("a" * 20, joined(lines))

    def test_the_detail_lists_reviews_and_who_is_asked(self):
        lines = texts(pull(pr(reviews={"sam": "CHANGES_REQUESTED"}, waiting_on=["alex"])))
        self.assertIn("  ✗ sam: changes requested", lines)
        self.assertIn("  … alex: asked", lines)


class Strip(unittest.TestCase):
    STEPS = [{"id": "a", "kind": "agent", "stage": "Build"}, {"id": "b", "kind": "agent", "stage": "Build"}, {"id": "c", "kind": "agent", "stage": "Test"}, {"id": "d", "kind": "draft_pr", "stage": "Deploy"}]

    def marks(self, **fields):
        staged = run(**fields)
        staged.pipeline = {"name": "x", "steps": self.STEPS}
        return [stage_state(staged, g)[:2] for g in stage_groups(self.STEPS)]

    def test_one_mark_per_stage(self):
        self.assertEqual(self.marks(step=1), [("◐", "green"), ("○", "dim"), ("○", "dim")])

    def test_finished_stages_are_green(self):
        self.assertEqual(self.marks(status="done", step=4), [("●", "green")] * 3)

    def test_a_stopped_stage_is_red(self):
        self.assertEqual(self.marks(status="parked", step=2), [("●", "green"), ("◐", "red"), ("○", "dim")])

    def test_waiting_on_a_person_is_amber(self):
        self.assertEqual(self.marks(status="waiting", step=0)[0], ("◐", "yellow"))

    def test_a_stage_that_went_round_again_stays_amber(self):
        self.assertEqual(self.marks(status="done", step=4, loops={"c": 1}), [("●", "green"), ("●", "yellow"), ("●", "green")])

    def test_each_stage_has_a_word(self):
        staged = run(status="done", step=4, loops={"c": 1})
        staged.pipeline = {"name": "x", "steps": self.STEPS}
        self.assertEqual([stage_state(staged, g)[2] for g in stage_groups(self.STEPS)], ["done", "done after rework", "done"])

    def test_attempt_counters_arent_rework(self):
        self.assertEqual(self.marks(status="done", step=4, loops={"c#": 2})[1], ("●", "green"))

    def test_a_dropped_stage_is_red(self):
        self.assertEqual(self.marks(status="done", landed="dropped", step=2)[1], ("◐", "red"))


class Errors(unittest.TestCase):
    def test_only_the_first_line_of_a_tools_error_shows(self):
        self.assertEqual(first_line("gh api failed: run gh auth login\nAlternatively, set GH_TOKEN"), "gh api failed: run gh auth login")


class Statuses(unittest.TestCase):
    def test_waiting_on_people_and_finished_work_dont_look_like_buttons(self):
        self.assertEqual(run_style(run(status="done")), "on-others")
        self.assertEqual(run_style(run(status="done", landed="dropped")), "dim")
        self.assertEqual(block("dim"), "dim")


class Colours(unittest.TestCase):
    def hues(self, available):
        with mock.patch.multiple(curses, use_default_colors=mock.DEFAULT, color_pair=mock.DEFAULT, COLORS=available, create=True), mock.patch.object(curses, "init_pair") as made:
            curses.color_pair.side_effect = lambda number: number
            styles = Board.colours(mock.Mock())
        return styles, {number: (front, behind) for number, front, behind in (c.args for c in made.call_args_list)}

    def test_someone_elses_work_is_cyan_on_the_terminals_own_scheme(self):
        styles, pairs = self.hues(256)
        self.assertEqual(pairs[styles["others"]], (6, -1))
        self.assertEqual(pairs[styles["on-others"]], (0, 6))
        self.assertEqual(pairs[styles["row-"]], (-1, 8))

    def test_others_rows_stay_darker_than_the_selection(self):
        styles, pairs = self.hues(256)
        self.assertEqual(pairs[styles["row-theirs"]], (0, 8))
        self.assertEqual(styles["theirs"], styles["dim"])

    def test_bright_colours_fall_back_on_eight(self):
        styles, pairs = self.hues(8)
        self.assertEqual(pairs[styles["red"]], (1, -1))
        self.assertEqual(pairs[styles["row-"]], (-1, 0))


class Screen:
    """Enough of a curses window to draw on."""

    def __init__(self, width=120):
        self.width, self.marked = width, []

    def getmaxyx(self):
        return 30, self.width

    def erase(self):
        pass

    def refresh(self):
        pass

    def addnstr(self, y, x, text, size, attr):
        pass

    def chgat(self, y, x, size, attr):
        self.marked.append((y, x, size))


class Reach(Screen):
    """Remembers the furthest column anything was drawn to."""

    reach = 0

    def addnstr(self, y, x, text, size, attr):
        self.reach = max(self.reach, x + min(columns(text), size))


class Keys(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name))
        for key in ("1", "2"):
            self.store.save(run(key, pane=f"w{key}:p1"))
            self.store.event(run(key), "claimed", override=False, restart=False)
        self.tools = mock.Mock()
        engine = mock.Mock(store=self.store, tools=self.tools, **{"queue_place.return_value": 0, "reviewable.return_value": False, "review_ready.return_value": False, "delivered.return_value": False, "handover.return_value": "", "budget.return_value": None})
        engine.throttle.hold_new.return_value = ""
        engine.throttle.pace.return_value = {"5h": (10, 3600)}
        engine.choices = lambda found: Engine.choices(engine, found)
        self.board = Board(engine, {"repos": {}}, lambda: 500.0)

    def tap(self, x, y, width):
        self.board.mouse(x, y, curses.BUTTON1_PRESSED, width)
        return self.board.mouse(x, y, curses.BUTTON1_RELEASED, width)

    def drag(self, start, end, width=119):
        self.board.mouse(*start, curses.BUTTON1_PRESSED, width)
        self.board.mouse(*end, curses.REPORT_MOUSE_POSITION, width)
        return self.board.mouse(*end, curses.BUTTON1_RELEASED, width)

    def drawn(self, width=120):
        self.board.draw(Screen(width), collections.defaultdict(int))

    def spot(self, wanted):
        return next((left, top) for top, left, _, action in self.board.regions if action == wanted)

    def test_a_budget_stop_shows_the_spend_not_the_finished_report(self):
        found = run("1", status="waiting", over_budget=True, reason="It has spent $23.10 of its $20.00 budget: plan $23.10.", pane="w1:p1")
        self.store.save(found)
        report = self.store.files(found) / f"{found.current['id']}.md"
        report.write_text("## Needs you\n\n- Something from the report\n", encoding="utf-8")
        self.board.engine.budget.return_value = (23.1, 20.0)
        self.board.reload()
        text = joined(self.board.detail((found.repo, found.key), 100))
        self.assertIn("It has spent $23.10 of its $20.00 budget", text)
        self.assertIn("$23.10 of $20.00 budget", text.replace("It has spent $23.10 of its $20.00 budget", ""))
        self.board.engine.budget_for.return_value = 20
        [card] = self.board.cards(found)
        self.assertEqual((card.question, card.context, card.options[0]), (found.reason, (), ("Carry on, with another $20.00", "pass", "")))
        self.assertEqual(self.board.stop_report(found), ("", ""))

    def notified(self, key, at):
        self.store.save(run(key, status="waiting", reason="Ask: which?"))
        self.store.write(FOCUS, {"ref": ["r", key], "at": at})
        self.board.reload()

    def test_the_board_opens_on_what_the_notification_was_about(self):
        self.board.tab = BACKLOG
        self.notified("2", 1.0)
        self.assertEqual((self.board.tab, self.board.picked), (0, ("r", "2")))

    def test_it_opens_there_once(self):
        self.notified("2", 1.0)
        self.board.press(curses.KEY_UP)
        self.board.tab = BACKLOG
        self.store.event(run("1"), "claimed", override=False, restart=False)
        self.board.reload()
        self.assertEqual(self.board.tab, BACKLOG)

    def test_a_card_half_answered_stays_put(self):
        self.board.asking = Ask("1", "?", (), (), "", "")
        self.notified("2", 1.0)
        self.assertIsNone(self.board.picked)

    def test_enter_opens_the_selected_run_and_esc_goes_back(self):
        self.board.press(curses.KEY_DOWN)
        self.board.press(10)
        self.assertEqual(self.board.open, ("r", "2"))
        self.assertIn("Workflow", joined(self.board.lines(100)))
        self.board.press(27)
        self.assertIsNone(self.board.open)

    def test_q_backs_out_of_a_run_then_leaves(self):
        self.board.press(10)
        self.assertTrue(self.board.press(ord("q")))
        self.assertFalse(self.board.press(ord("q")))

    def test_it_opens_on_now_with_tabs_in_workflow_order(self):
        self.assertEqual(self.board.tab, 0)
        self.assertLess(self.board.header().text.index("Backlog"), self.board.header().text.index("Delivery"))
        self.assertLess(self.board.header().text.index("Delivery"), self.board.header().text.index("Review"))

    def test_w_draws_the_board_phone_wide_and_back(self):
        screen = Reach(200)
        self.board.draw(screen, collections.defaultdict(int))
        self.assertTrue(self.board.edge)
        self.board.press(ord("w"))
        screen.reach = 0
        self.board.draw(screen, collections.defaultdict(int))
        self.assertEqual(self.board.edge, 0)
        self.assertLessEqual(screen.reach, 56)
        self.assertIn("w wide", joined(self.board.note(56)))
        self.board.press(ord("w"))
        self.board.draw(screen, collections.defaultdict(int))
        self.assertTrue(self.board.edge)

    def test_a_narrow_status_line_folds_and_keeps_every_part(self):
        self.board.press(ord("w"))
        screen = Reach(200)
        self.board.draw(screen, collections.defaultdict(int))
        self.assertLessEqual(screen.reach, 56)
        bottom = [" ".join(text for _, text in self.board.painted[y]) for y in (28, 29)]
        self.assertIn("RAM", bottom[0])
        self.assertIn("not updated yet", bottom[1])

    def test_a_narrow_header_names_only_the_current_tab(self):
        self.assertIn("Backlog", self.board.header(120).text)
        narrow = self.board.header(40).text
        self.assertIn("Now", narrow)
        self.assertNotIn("Backlog", narrow)
        self.assertLessEqual(columns(narrow), 40)

    def test_the_keys_fold_onto_rows_that_fit(self):
        rows = self.board.note(30)
        self.assertGreater(len(rows), 1)
        self.assertTrue(all(columns(row.text) <= 30 for row in rows))
        keys = [span.text for row in rows for span in row.spans if span.text.strip()]
        self.assertEqual(keys, [span.text for span in self.board.footer(30).spans if span.text.strip()])

    def test_backlog_is_where_nothing_opens(self):
        self.board.press(ord("\t"))
        self.board.press(10)
        self.assertEqual((self.board.tab, self.board.open), (1, None))

    def test_shift_tab_goes_back_and_wraps_round(self):
        self.board.press(curses.KEY_BTAB)
        self.assertEqual(self.board.tab, 5)
        self.board.press(curses.KEY_BTAB)
        self.assertEqual(self.board.tab, 4)

    def test_a_pr_opens_and_g_finds_its_run(self):
        self.store.save(run("1", pane="w1:p1", pr="u"))
        self.store.write(SNAPSHOT, {"repos": {}, "prs": {"polled_at": 200.0, "error": "", "items": [pr()]}})
        self.board.reload()
        self.board.tab = DELIVERY
        self.board.press(ord("\t"))
        self.assertIn("updated 5m ago", self.board.status().text)
        self.board.press(10)
        self.assertEqual(self.board.open, ("#pr", "u"))
        self.assertIn("Reviews", joined(self.board.lines(100)))
        self.board.press(ord("g"))
        self.tools.focus.assert_called_once_with("w1:p1")

    def test_the_selection_follows_the_run_when_rows_reorder(self):
        self.board.press(curses.KEY_DOWN)
        self.store.save(run("1", "parked", pane="w1:p1"))
        self.board.seen = None
        self.board.reload()
        self.assertEqual(self.board.selected(self.board.lines(100)), ("r", "2"))

    def test_g_goes_to_the_run_and_reports_a_lost_workspace(self):
        self.board.press(ord("g"))
        self.tools.focus.assert_called_once_with("w1:p1")
        self.tools.focus.side_effect = ToolError("gone")
        self.board.press(ord("g"))
        self.assertIn("no workspace", self.board.footer().text)
        self.board.press(curses.ERR)
        self.assertIn("no workspace", self.board.footer().text)
        self.board.press(curses.KEY_DOWN)
        self.assertNotIn("no workspace", self.board.footer().text)

    def test_a_new_file_shows_on_the_next_reload_and_opening_makes_no_calls(self):
        self.assertIn("not updated yet", self.board.status().text)
        self.store.write(SNAPSHOT, {"repos": {"r": {"polled_at": 200.0, "error": "", "items": []}}})
        self.board.reload()
        self.assertIn("updated 5m ago", self.board.status().text)
        self.tools.assert_not_called()

    def test_what_a_step_was_told_stays_off_the_board(self):
        found = run("1", "parked")
        self.store.save(found)
        for name in ("build.md", "prompt-build.md"):
            (self.store.files(found) / name).write_text("x", encoding="utf-8")
        self.assertEqual([Path(p).name for p in self.board.reports(found)], ["build.md"])

    def test_tabs_show_what_needs_attention(self):
        self.store.save(run("1", "parked"))
        self.board.seen = None
        self.board.reload()
        self.assertIn(" ▸ Delivery 1 ", self.board.header().text)

    def test_preparing_is_not_delivery(self):
        self.store.save(run("prep-2", preparing=True, your_turn=True))
        self.board.seen = None
        self.board.reload()
        self.assertEqual([r.key for r in self.board.building() if r.preparing], [])

    def test_r_refreshes_once_at_a_time(self):
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.press(ord("r"))
            self.board.press(ord("r"))
            self.assertEqual(thread.call_count, 1)
            thread.call_args.kwargs["target"]()
        self.tools.workshop.assert_called_once_with("refresh")
        self.assertFalse(self.board.refreshing)

    def test_capital_l_opens_the_lead_chat(self):
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.press(ord("L"))
            thread.call_args.kwargs["target"]()
        self.tools.workshop.assert_called_once_with("lead")

    def stopped(self, status="parked", step=0):
        self.store.save(run("1", status, step=step, reason="Stuck", pane="w1:p1"))
        self.board.seen = None
        self.board.reload()

    def type_in(self, text):
        for letter in text:
            self.board.press(ord(letter))

    def sent(self):
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.press(10)
            thread.call_args.kwargs["target"]()
        return self.tools.workshop.call_args.args

    def test_a_running_run_offers_no_actions(self):
        self.assertNotIn("drop", self.board.footer().text)
        self.board.press(ord("d"))
        self.assertIsNone(self.board.asking)

    def test_a_stopped_run_offers_answer_and_drop(self):
        self.stopped()
        footer = self.board.footer().text
        self.assertIn("a answer", footer)
        self.assertIn("d drop", footer)
        self.assertEqual(self.board.run_actions(self.board.runs[0]), {ord("a"): "a answer", ord("d"): "d drop"})

    def test_a_blank_answer_on_a_stop_runs_it_again(self):
        self.stopped()
        self.board.press(ord("a"))
        self.assertIn("› Run it again", joined(self.board.note(80)))
        self.assertEqual(self.sent(), ("retry", "1"))

    def test_a_run_that_lists_prs_offers_to_approve_and_merge_them(self):
        self.stopped(status="waiting")
        (self.store.files(self.board.runs[0]) / "merges.md").write_text("https://github.com/o/r/pull/1\nhttps://github.com/o/r/pull/2\n", encoding="utf-8")
        self.board.press(ord("a"))
        self.assertEqual(self.board.asking.options[0][:2], ("Approve and merge the 2 PRs listed", "merge-listed"))
        self.assertEqual(self.sent(), ("merge-listed", "1"))

    def answered_with_lead(self, left):
        self.stopped(status="waiting")
        self.board.press(ord("a"))
        self.type_in("Use dev")
        with mock.patch("workshop.board.question", return_value="Stuck"), mock.patch("workshop.board.left", return_value=left):
            sent = self.sent()
        self.board.carry_on()
        return sent

    def test_an_answer_becomes_a_standing_decision_only_on_a_yes(self):
        self.answered_with_lead(True)
        self.assertEqual(self.board.asking.command, "keep")
        self.assertEqual(self.sent(), ("keep", "1", "Use dev"))

    def test_no_offer_to_keep_an_answer_the_lead_agent_never_saw(self):
        self.answered_with_lead(False)
        self.assertNotEqual(getattr(self.board.asking, "command", ""), "keep")

    def test_a_stop_offers_a_talk_and_it_leaves_the_card_for_later(self):
        self.stopped()
        self.board.press(ord("a"))
        self.assertIn("Talk it through", joined(self.board.note(80)))
        while self.board.asking.options[self.board.choice][1] != "talk":
            self.board.press(curses.KEY_DOWN)
        self.assertEqual(self.sent(), ("talk", "1"))
        self.assertIsNone(self.board.asking)
        self.assertEqual(self.board.follow, "")

    def test_a_talk_is_never_the_default(self):
        self.board.begin_note(Ask("1", "Which API?", (), (("Talk it through with Claude first", "talk", ""),), "Answer", "answer"))
        self.assertEqual(self.board.choice, 1)

    def test_the_status_line_says_which_repo_the_pile_is_in(self):
        self.store.save(run("3", "parked"))
        self.store.save(Run(repo="q", key="9", repo_path="/", base="main", pipeline=PIPELINE, status="parked"))
        self.board.seen = None
        self.board.reload()
        self.board.tab = 0
        chips = [span for line in self.board.listing(WIDE)[:1] for span in line.spans if span.action]
        self.assertEqual(sorted(span.text.split()[0] for span in chips), ["q", "r"])
        self.board.click_action(chips[0].action)
        self.assertEqual(self.board.filter, chips[0].text.split()[0])
        self.assertNotIn("waiting:", self.board.status().text)

    def test_words_on_a_stop_steer_the_next_try(self):
        self.stopped()
        self.board.press(ord("a"))
        self.type_in("use q and r")
        self.assertEqual(self.sent(), ("retry", "1", "use q and r"))

    def noted(self, text, width=40):
        self.stopped()
        self.board.press(ord("a"))
        self.type_in(text)
        return texts(self.board.note(width))

    def test_a_long_note_wraps_and_stays_in_view(self):
        shown = self.noted("word " * 30)
        self.assertGreater(len(shown), 3)
        self.assertTrue(all(columns(line) <= 40 for line in shown))
        self.assertIn("▌", "".join(shown))

    def test_a_very_long_note_stops_growing_and_follows_the_cursor(self):
        shown = self.noted("word " * 200)
        self.assertLessEqual(len(shown), NOTE_ROWS + 8)
        self.assertIn("▌", "".join(shown))
        for _ in range(900):
            self.board.press(curses.KEY_LEFT)
        self.assertIn("▌", joined(self.board.note(40)))

    def test_a_note_keeps_the_report_in_view(self):
        self.noted("short")
        self.assertLess(len(self.board.note(100)), NOTE_ROWS + 3)

    def test_the_cursor_moves_and_typing_goes_there(self):
        self.noted("helo")
        self.board.press(curses.KEY_LEFT)
        self.type_in("l")
        self.assertEqual(self.board.typed, "hello")
        self.board.press(curses.KEY_HOME)
        self.type_in("o")
        self.board.press(curses.KEY_END)
        self.type_in("!")
        self.assertEqual(self.board.typed, "ohello!")

    def test_delete_takes_the_next_letter(self):
        self.noted("abc")
        self.board.press(curses.KEY_HOME)
        self.board.press(curses.KEY_DC)
        self.assertEqual(self.board.typed, "bc")

    def test_backspace_works_mid_note(self):
        self.noted("abc")
        self.board.press(curses.KEY_LEFT)
        self.board.press(127)
        self.assertEqual(self.board.typed, "ac")

    def test_ctrl_w_takes_a_word_and_ctrl_u_the_rest(self):
        self.noted("one two three")
        self.board.press(23)
        self.assertEqual(self.board.typed, "one two ")
        self.board.press(21)
        self.assertEqual(self.board.typed, "")

    def test_esc_keeps_a_draft_for_that_key_and_run(self):
        self.noted("half a thought")
        self.board.press(27)
        self.board.press(ord("a"))
        self.assertEqual(self.board.typed, "half a thought")
        self.type_in(" done")
        self.board.press(27)
        self.board.press(ord("d"))
        self.assertEqual(self.board.typed, "")

    def test_sending_clears_the_draft(self):
        self.noted("words")
        self.assertEqual(self.sent(), ("retry", "1", "words"))
        self.board.press(ord("a"))
        self.assertEqual(self.board.typed, "")

    def test_a_paste_goes_in_whole_even_with_line_breaks(self):
        self.noted("start ")
        self.board.paste(Pasted(b"[200~one\r\ntwo\xc2\xa3\033[201~"))
        self.assertEqual(self.board.typed, "start one\ntwo£")
        self.assertIsNotNone(self.board.asking)

    def test_a_pasted_note_shows_its_lines(self):
        self.noted("")
        self.board.paste(Pasted(b"[200~one\ntwo\033[201~"))
        self.assertIn("   one", texts(self.board.note(80)))

    def test_a_plain_escape_is_still_an_escape(self):
        self.noted("x")
        with mock.patch("workshop.board.curses.ungetch"):
            self.assertEqual(self.board.paste(Pasted(b"")), 27)

    def test_keys_after_an_escape_arent_lost(self):
        self.noted("x")
        with mock.patch("workshop.board.curses.ungetch") as back:
            self.assertEqual(self.board.paste(Pasted(b"ab")), 27)
        self.assertEqual([c.args[0] for c in back.call_args_list], [ord("b"), ord("a")])

    def test_a_failure_stays_until_a_key_and_shows_in_full(self):
        self.tools.workshop.side_effect = ToolError("word " * 40)
        self.stopped()
        self.board.press(ord("d"))
        self.sent()
        self.board.clock = lambda: 5000.0
        self.assertGreater(len(self.board.note(40)), 3)
        self.assertEqual(joined(self.board.note(40)).count("word"), 40)
        self.board.press(ord("j"))
        self.assertNotIn("word", joined(self.board.note(40)))

    def test_typing_takes_backspace_and_esc_cancels(self):
        self.stopped()
        self.board.press(ord("a"))
        self.type_in("ab")
        self.board.press(127)
        self.assertEqual(self.board.typed, "a")
        self.board.press(27)
        self.assertIsNone(self.board.asking)
        self.tools.workshop.assert_not_called()

    def test_enter_during_another_command_queues_your_words_behind_it(self):
        self.stopped()
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.press(ord("r"))
            self.board.press(ord("a"))
            self.type_in("keep me")
            self.board.press(10)
            self.assertIsNone(self.board.asking)
            self.assertIn("1 queued", "".join(span.text for span in self.board.footer().spans))
            thread.call_args.kwargs["target"]()
        self.assertEqual(self.tools.workshop.call_args_list[:2], [mock.call("refresh"), mock.call("retry", "1", "keep me")])
        self.assertFalse(self.board.refreshing)

    def reported(self):
        self.board.press(10)
        path = self.store.files(run("1")) / "plan.md"
        path.write_text("Line one\n\nLine two\n", encoding="utf-8")
        return str(path)

    def test_a_report_opens_and_esc_returns_to_the_run(self):
        path = self.reported()
        self.assertIn("plan.md", joined(self.board.lines(100)))
        self.board.press(10)
        self.assertEqual(self.board.viewing, path)
        self.assertIn("Line two", joined(self.board.lines(100)))
        self.board.press(27)
        self.assertEqual((self.board.viewing, self.board.open), ("", ("r", "1")))

    def test_clicking_a_report_opens_it(self):
        path = self.reported()
        self.drawn()
        x, y = self.spot(("#file", path))
        self.tap(x + 3, y, 119)
        self.assertEqual(self.board.viewing, path)

    def test_the_status_follows_the_title_and_pr(self):
        lines = texts(drill(run(status="done", opened=True, pr="http://p/1"), [], "T", "", "/f", 90, handover="- New flag\nRecommendation: approve"))
        self.assertTrue(lines[1].startswith("PR:"))
        self.assertIn("waiting", lines[2])
        self.assertLess(2, next(i for i, t in enumerate(lines) if "Recommendation" in t))

    def draft(self):
        self.board.engine.reviewable.return_value = self.board.engine.review_ready.return_value = True
        self.store.save(run("7", status="done", pr="http://p/7", pane="w1:p1"))
        self.board.picked = ("r", "7")
        self.board.seen = None
        self.board.reload()

    def test_a_draft_only_offers_the_review(self):
        self.draft()
        self.assertIn("g review", self.board.footer().text)
        self.assertNotIn("ready", self.board.footer().text)
        self.board.press(ord("m"))
        self.assertIsNone(self.board.asking)

    def test_g_on_a_draft_goes_there_then_reopens_the_review(self):
        self.draft()
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.press(ord("g"))
            self.tools.focus.assert_called_once_with("w1:p1")
            thread.call_args.kwargs["target"]()
        self.tools.workshop.assert_called_once_with("review", "7")

    def on_pr(self, **fields):
        self.store.write(SNAPSHOT, {"repos": {}, "prs": {"polled_at": 200.0, "error": "", "items": [pr(**fields)]}})
        self.board.seen = None
        self.board.reload()
        self.board.tab = REVIEW
        self.board.picked = ("#pr", self.board.snapshot["prs"]["items"][0]["url"])

    def test_a_key_starts_an_ai_review_of_the_selected_pr(self):
        self.on_pr()
        self.assertIn("a ai review", self.board.footer().text)
        url = self.board.picked[1]
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.press(ord("a"))
            thread.call_args.kwargs["target"]()
        self.tools.workshop.assert_called_once_with("pr", url)

    def test_a_pr_with_a_run_or_merged_offers_no_ai_review(self):
        self.on_pr(move="done")
        self.assertNotIn("a ai review", self.board.footer().text)
        self.on_pr()
        self.store.save(run("pr-7", pr=self.board.picked[1]))
        self.board.seen = None
        self.board.reload()
        self.assertNotIn("a ai review", self.board.footer().text)
        self.board.press(ord("a"))
        self.tools.workshop.assert_not_called()

    def test_a_capital_key_uses_the_other_mode_and_m_claims(self):
        self.on_pr()
        url = self.board.picked[1]
        self.assertIn("A ai review, claimed", self.board.footer().text)
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.press(ord("A"))
            thread.call_args.kwargs["target"]()
        self.tools.workshop.assert_called_once_with("pr", url, "--claimed")
        self.tools.workshop.reset_mock()
        self.store.save(run("pr-7", status="done", pr=url, reviewing=True))
        self.board.seen = None
        self.board.reload()
        self.assertIn("m claim", self.board.footer().text)
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.press(ord("m"))
            thread.call_args.kwargs["target"]()
        self.tools.workshop.assert_called_once_with("claim", "pr-7")

    def test_a_review_shows_on_review_and_not_on_delivery(self):
        self.on_pr()
        self.store.save(run("pr-7", status="running", pr=self.board.picked[1], reviewing=True))
        self.board.seen = None
        self.board.reload()
        self.assertIn("working", joined(self.board.listing(WIDE)))
        self.board.tab = DELIVERY
        self.assertNotIn("pr-7", joined(self.board.listing(WIDE)))

    def test_the_detail_gives_the_recommendation(self):
        self.on_pr()
        self.store.save(run("pr-7", status="done", pr=self.board.picked[1], reviewing=True))
        self.board.engine.handover.return_value = "Intent: x\nRecommendation: approve. It only adds a file."
        self.board.seen = None
        self.board.reload()
        self.assertEqual(self.board.advice(self.board.run_of(self.board.picked)), "AI: approve")
        self.assertIn(" check ", joined(self.board.detail(self.board.picked, WIDE)))

    def test_a_delivered_draft_is_drafted_until_you_let_it_go(self):
        draft = run("5", "done", pr="u")
        self.assertEqual(draft.label, "drafted")
        self.assertIn("Needs you", joined(deliveries([draft], [], lambda r: "", WIDE)))
        draft.opened = True
        self.assertEqual(draft.label, "in review")

    def test_a_talk_waiting_for_you_needs_you(self):
        talking = run("prep-5", "running", your_turn=True, preparing=True)
        text = joined(deliveries([talking], [], lambda r: "", WIDE))
        self.assertIn("Needs you 1", text)
        self.assertNotIn("With agents", text)

    def test_a_merge_moves_a_ticket_to_operate(self):
        self.store.save(run("8", status="done", pr="u", deployed="preprod"))
        self.store.save(run("9", status="done", pr="v", landed="merged"))
        self.store.save(run("sweep-docs-1", status="waiting", sweeping="docs"))
        self.store.save(run("3", status="waiting"))
        self.board.seen = None
        self.board.reload()
        self.assertEqual({"3", "8", "9", "sweep-docs-1"} & {r.key for r in self.board.building()}, {"3"})
        self.board.tab = OPERATE
        text = joined(self.board.listing(WIDE))
        self.assertIn("r/8", text)
        self.assertIn("r/sweep-docs-1", text)
        self.assertEqual(len(self.board.piles()[OPERATE]), 1)

    def test_a_delivered_draft_stays_on_delivery_until_you_let_it_go(self):
        self.on_pr()
        self.store.save(run("9", status="done", pr=self.board.picked[1]))
        self.board.engine.reviewable.return_value = True
        self.board.seen = None
        self.board.reload()
        self.assertEqual(self.board.pr_items(), [])

    def test_drafts_arent_in_review_unless_a_run_is_on_one(self):
        self.on_pr(state="draft")
        self.assertEqual(self.board.pr_items(), [])
        self.store.save(run("pr-7", status="running", pr=self.board.picked[1], reviewing=True))
        self.board.seen = None
        self.board.reload()
        self.assertEqual(len(self.board.pr_items()), 1)

    def test_a_draft_you_opened_yourself_is_in_review(self):
        self.on_pr(state="draft", mine=True)
        self.assertEqual(len(self.board.pr_items()), 1)
        self.assertIn("draft", joined(self.board.listing(WIDE)))

    def test_o_passes_on_the_selected_prs_link(self):
        self.on_pr()
        self.board.engine.tools.open_link.return_value = "Link copied"
        self.assertIn("o link", self.board.footer().text)
        self.board.press(ord("o"))
        self.board.engine.tools.open_link.assert_called_once_with(self.board.picked[1])
        self.assertEqual(self.board.message, "Link copied")

    def test_a_row_without_a_pr_has_no_link(self):
        self.store.save(run("7"))
        self.board.seen = None
        self.board.reload()
        self.board.tab = DELIVERY
        self.assertNotIn("o link", self.board.footer().text)

    def test_now_lists_runs_and_prs_in_one_order_and_each_once(self):
        self.store.save(run("3", "parked", pr="u"))
        self.store.save(run("4", "waiting"))
        self.store.save(run("5", "done", pr="z"))
        self.store.write(SNAPSHOT, {"repos": {}, "prs": {"polled_at": 200.0, "error": "", "items": [pr("u"), pr("v"), pr("w", mine=True, state="approved")]}})
        self.board.seen = None
        self.board.reload()
        self.board.tab = 0
        rows = self.board.choices(self.board.listing(WIDE))
        self.assertEqual(rows.count(("#pr", "u")), 1)
        self.assertEqual(rows[0], ("#pr", "u"))
        self.assertLess(rows.index(("r", "4")), rows.index(("r", "5")))
        self.assertLess(rows.index(("r", "5")), rows.index(("#pr", "w")))
        self.assertLess(rows.index(("#pr", "w")), rows.index(("#pr", "v")))

    def test_now_rows_say_which_tab_they_belong_to(self):
        self.store.save(run("4", "waiting"))
        self.store.save(run("6", "waiting", sweeping="docs"))
        self.store.write(SNAPSHOT, {"repos": {}, "prs": {"polled_at": 200.0, "error": "", "items": [pr("u")]}})
        self.board.seen = None
        self.board.reload()
        self.board.tab = 0
        kinds = {line.ref: line.text.split()[0] for line in self.board.listing(WIDE) if line.ref}
        self.assertEqual([kinds[ref] for ref in (("r", "4"), ("r", "6"), ("#pr", "u"))], ["▸", "⟳", "⌕"])

    def test_now_with_nothing_says_so(self):
        self.board.tab = 0
        self.assertIn("Nothing needs you", joined(self.board.listing(WIDE)))

    def test_your_own_pr_has_no_ai_review(self):
        for state in ("approved", "checks failing", "awaiting review"):
            self.on_pr(mine=True, state=state)
            self.assertNotIn("ai review", self.board.footer().text)

    def test_dealing_with_a_row_selects_the_next(self):
        self.store.write(SNAPSHOT, {"repos": {}, "prs": {"polled_at": 1.0, "error": "", "items": [pr("a"), pr("b")]}})
        self.board.seen = None
        self.board.reload()
        self.board.tab, self.board.picked = REVIEW, ("#pr", "b")
        self.store.write(SNAPSHOT, {"repos": {}, "prs": {"polled_at": 2.0, "error": "", "items": [pr("a"), pr("b", "others", state="waiting for fixes")]}})
        self.board.seen = None
        self.board.reload()
        self.assertEqual(self.board.selected(self.board.listing(WIDE)), ("#pr", "a"))

    def test_a_row_that_didnt_need_you_keeps_its_selection(self):
        items = [pr("a"), pr("b", "others")]
        self.store.write(SNAPSHOT, {"repos": {}, "prs": {"polled_at": 1.0, "error": "", "items": items}})
        self.board.seen = None
        self.board.reload()
        self.board.tab, self.board.picked = REVIEW, ("#pr", "b")
        self.store.write(SNAPSHOT, {"repos": {}, "prs": {"polled_at": 2.0, "error": "", "items": items}})
        self.board.seen = None
        self.board.reload()
        self.assertEqual(self.board.picked, ("#pr", "b"))

    def test_a_used_up_limit_backs_off(self):
        self.board.snapshot = {"prs": {"error": "API rate limit already exceeded"}}
        self.board.caught = 400.0
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.catch_up()
        thread.assert_not_called()

    def test_an_action_refreshes_once_and_quietly(self):
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.catch_up()
            thread.return_value.start.assert_called_once()
            thread.call_args.kwargs["target"]()
        self.tools.workshop.assert_called_once_with("refresh")
        self.assertFalse(self.board.refreshing)

    def test_a_paste_with_no_box_open_goes_nowhere(self):
        self.assertEqual(self.board.paste(Pasted(b"[200~one\033[201~")), curses.ERR)

    def test_a_claimed_review_offers_no_claim(self):
        self.on_pr()
        self.store.save(run("pr-7", status="done", pr=self.board.picked[1], reviewing=True, claimed=True))
        self.board.seen = None
        self.board.reload()
        self.assertNotIn("m claim", self.board.footer().text)

    def test_a_fixed_pr_offers_asking_for_re_review_and_nothing_else(self):
        self.on_pr(mine=True, state="re-review")
        footer = self.board.footer().text
        self.assertIn("a re-review", footer)
        self.assertNotIn("ai re", footer)
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.press(ord("a"))
            thread.call_args.kwargs["target"]()
        self.assertEqual(self.tools.workshop.call_args_list[0].args, ("rerequest", self.board.picked[1]))

    def test_your_pr_that_lost_an_approval_offers_asking_again_and_says_why(self):
        self.store.write(APPROVALS, {"u": {"repo": "r", "key": "7", "had": [], "at": 0.0, "lost": ["ana"]}})
        self.on_pr(mine=True, move="others", state="awaiting review")
        self.assertIn("a re-review", self.board.footer().text)
        self.assertIn("A push took away ana's approval.", joined(self.board.pull_context(self.board.pr_items()[0], WIDE)))
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.press(ord("a"))
            thread.call_args.kwargs["target"]()
        self.assertEqual(self.tools.workshop.call_args_list[0].args, ("rerequest", "u"))

    def test_an_approval_given_again_or_failing_ci_leaves_asking_again_off(self):
        self.store.write(APPROVALS, {"u": {"repo": "r", "key": "7", "had": [], "at": 0.0, "lost": ["ana"]}})
        for fields in ({"reviews": {"ana": "APPROVED"}}, {"checks": "FAILURE"}):
            with self.subTest(**fields):
                self.on_pr(mine=True, move="others", state="awaiting review", **fields)
                self.assertNotIn("a re-review", self.board.footer().text)

    def test_comments_on_your_pr_offer_an_ai_reply(self):
        self.on_pr(mine=True, state="comments to address")
        self.assertIn("a ai reply", self.board.footer().text)
        self.assertNotIn("a ai review", self.board.footer().text)
        url = self.board.picked[1]
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.press(ord("a"))
            thread.call_args.kwargs["target"]()
        self.tools.workshop.assert_called_once_with("reply", url)

    def test_failing_ci_on_your_pr_offers_a_fix_before_a_reply(self):
        self.on_pr(mine=True, state="checks failing", checks="FAILURE", threads=2)
        self.assertIn("a fix CI", self.board.footer().text)
        url = self.board.picked[1]
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.press(ord("a"))
            thread.call_args.kwargs["target"]()
        self.tools.workshop.assert_called_once_with("fix-ci", url)

    def test_your_approved_pr_merges_after_you_confirm(self):
        self.on_pr(mine=True, state="approved")
        self.assertIn("M merge", self.board.footer().text)
        url = self.board.picked[1]
        self.board.press(ord("M"))
        self.assertTrue(self.board.asking.question.startswith("Merge #"))
        self.assertNotIn("admin", self.board.asking.question)
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.press(10)
            thread.call_args.kwargs["target"]()
        self.tools.workshop.assert_called_once_with("merge", url)

    def test_a_draft_or_someone_elses_pr_offers_no_merge(self):
        for fields in ({"mine": True, "state": "draft"}, {"mine": False, "state": "approved"}):
            self.on_pr(**fields)
            self.assertNotIn("M merge", self.board.footer().text)

    def test_a_repo_set_to_admin_says_so_before_the_merge(self):
        self.on_pr(mine=True, state="review")
        self.board.cfg = {"repos": {self.board.picked[1].split("/pull/")[0].rsplit("/", 1)[-1]: {"merge": "admin"}}}
        self.board.press(ord("M"))
        self.assertIn("with admin override", self.board.asking.question)

    def test_a_fix_under_way_offers_no_second_one(self):
        self.on_pr(mine=True, state="checks failing", checks="FAILURE")
        self.store.save(run("ci-7", pr=self.board.picked[1], fixing=True))
        self.board.seen = None
        self.board.reload()
        self.assertNotIn("a fix CI", self.board.footer().text)

    def test_a_delivered_draft_with_failing_ci_offers_a_fix_from_delivery(self):
        self.on_pr(url="https://example.test/pr/9", mine=True, state="draft", checks="ERROR")
        self.store.save(run("9", status="done", pr="https://example.test/pr/9"))
        self.board.engine.delivered.return_value = True
        self.board.seen = None
        self.board.reload()
        self.board.tab, self.board.picked = DELIVERY, ("r", "9")
        self.assertIn("a fix CI", self.board.footer().text)

    def test_a_reply_under_way_offers_no_second_one(self):
        self.on_pr(mine=True, state="changes requested")
        self.store.save(run("reply-7", pr=self.board.picked[1], replying=True))
        self.board.seen = None
        self.board.reload()
        self.assertNotIn("a ai reply", self.board.footer().text)

    def test_new_commits_offer_another_ai_review(self):
        self.board.engine.review_ready.return_value = True
        self.on_pr(state="re-review")
        url = self.board.picked[1]
        self.store.save(run("pr-7", status="done", pr=url))
        self.board.seen = None
        self.board.reload()
        self.assertIn("a ai review", self.board.footer().text)
        self.on_pr(state="waiting for fixes")
        self.assertNotIn("a ai review", self.board.footer().text)

    def test_a_message_clears_by_itself(self):
        now = [500.0]
        self.board.clock = lambda: now[0]
        self.board.say("Hello")
        self.assertIn("Hello", self.board.footer().text)
        now[0] += 6
        self.assertIn("g workspace", self.board.footer().text)

    def test_a_failed_command_shows_why(self):
        self.tools.workshop.side_effect = ToolError("no such run")
        self.stopped()
        self.board.press(ord("d"))
        self.sent()
        self.assertIn("no such run", self.board.footer().text)

    def test_enter_on_a_sweep_runs_it_now_after_a_yes(self):
        self.board.cfg = {"repos": {"r": {"sweeps": {"docs": "manual"}}}}
        self.board.tab = OPERATE
        self.assertIn("enter run now", self.board.footer(WIDE).text)
        self.board.press(10, WIDE)
        self.assertIn("Run the docs sweep on r now?", joined(self.board.note(100)))
        self.assertEqual(self.sent(), ("sweep", "r", "docs"))

    def test_p_on_the_backlog_asks_which_ticket_to_prepare(self):
        self.board.tab = BACKLOG
        self.assertIn("p prepare", self.board.footer().text)
        self.board.press(ord("p"))
        self.assertIn("idea", joined(self.board.note(100)))
        self.type_in("7")
        self.assertEqual(self.sent(), ("size", "7"))

    def test_with_several_repos_p_asks_which_one_first(self):
        self.board.cfg = {"repos": {"one": {}, "two": {}}}
        self.board.tab = BACKLOG
        self.board.press(ord("p"))
        self.assertEqual([label for label, _, _ in self.board.asking.options], ["one", "two"])
        self.board.press(curses.KEY_DOWN)
        self.board.press(10)
        self.assertEqual(self.board.typed, "")
        self.assertIn("in two?", joined(self.board.note(100)))
        self.type_in("7")
        self.assertEqual(self.sent(), ("size", "two/7"))

    def on_backlog(self):
        self.store.write(SNAPSHOT, {"repos": {"b": Backlog.snapshot["repos"]["r"]}})  # r has runs 1 and 2, so its cards would be started
        self.board.cfg = {"repos": {"b": {}}}
        self.board.seen = None
        self.board.reload()
        self.board.tab = BACKLOG

    def test_backlog_cards_are_chosen_down_each_column_then_across(self):
        self.on_backlog()
        lines = self.board.lines(WIDE)
        self.assertEqual(self.board.choices(lines), [("#ticket", f"b/{n}") for n in "1234"])
        at = lambda: self.board.selected(self.board.lines(WIDE))[1]  # noqa: E731
        self.board.press(curses.KEY_DOWN, WIDE)
        self.assertEqual(at(), "b/1")  # New has one card, so down stays
        self.board.press(curses.KEY_RIGHT, WIDE)
        self.assertEqual(at(), "b/2")  # Planned is empty, so right goes on to Designed
        self.board.press(curses.KEY_RIGHT, WIDE)
        self.board.press(curses.KEY_DOWN, WIDE)
        self.assertEqual(at(), "b/4")
        self.board.press(curses.KEY_UP, WIDE)
        self.assertEqual(at(), "b/3")

    def test_enter_opens_a_card_and_p_prepares_it(self):
        self.on_backlog()
        self.board.press(curses.KEY_RIGHT, WIDE)
        self.board.press(10, WIDE)
        self.assertIn("p starts the next Prepare talk", joined(self.board.lines(WIDE)))
        self.board.press(ord("p"), WIDE)
        self.assertEqual(self.board.asking.options[0][0], "b/2  Ready")
        self.assertEqual(self.sent(), ("size", "b/2"))

    def test_a_new_card_says_p_asks_its_size_first(self):
        self.on_backlog()
        self.board.press(10, WIDE)
        self.assertIn("p asks its size first", joined(self.board.lines(WIDE)))

    def asked_for_size(self, **entry):
        """You chose a ticket to prepare, and the size command has finished."""
        self.board.tab = BACKLOG
        self.board.press(ord("p"))
        self.type_in("7")
        self.sent()
        self.board.refreshing = False  # the thread was stubbed, so nothing else clears it
        self.board.pending.clear()
        if entry:
            self.store.write(SIZING, {"7": {"ticket": "r/7", "size": "", "why": "", "label": False, "ask": True} | entry})

    def sizes(self):
        return [label.split()[0] for label, _, _ in self.board.asking.options]

    def test_the_size_is_asked_with_the_suggestion_first_and_why(self):
        self.asked_for_size(size="L", why="Several parts.")
        self.board.carry_on()
        self.assertEqual(self.sizes(), ["L", "S", "M"])
        self.assertIn("Suggested L: Several parts.", joined(self.board.note(100)))
        self.assertEqual(self.sent(), ("prepare", "r/7", "--large"))

    def test_a_labelled_size_is_first_and_says_so(self):
        self.asked_for_size(size="S", label=True)
        self.board.carry_on()
        self.assertIn("It's labelled S.", joined(self.board.note(100)))
        self.assertEqual(self.sent(), ("prepare", "r/7", "--small"))

    def test_with_no_suggestion_medium_is_first(self):
        self.asked_for_size(size="")
        self.board.carry_on()
        self.assertEqual(self.sizes(), ["M", "S", "L"])
        self.assertEqual(self.sent(), ("prepare", "r/7", "--medium"))

    def test_the_size_question_takes_no_words_of_your_own(self):
        self.asked_for_size(size="")
        self.board.carry_on()
        self.type_in("huge")
        self.board.press(curses.KEY_DOWN)
        self.board.press(curses.KEY_DOWN)
        self.board.press(curses.KEY_DOWN)
        self.assertEqual(self.sent(), ("prepare", "r/7", "--large"))

    def test_a_ticket_past_new_is_prepared_at_once(self):
        self.asked_for_size(ask=False)
        with mock.patch("workshop.board.threading.Thread"):
            self.board.carry_on()
        self.assertIsNone(self.board.asking)
        self.assertEqual(self.board.pending, [("prepare", "r/7")])

    def test_the_size_waits_for_the_command(self):
        self.asked_for_size(size="S")
        self.board.refreshing = True
        self.board.carry_on()
        self.assertIsNone(self.board.asking)
        self.board.refreshing = False
        self.board.carry_on()
        self.assertEqual(self.board.asking.key, "r/7")

    def test_the_size_never_replaces_a_question_youre_answering(self):
        self.asked_for_size(size="S")
        self.board.press(ord("p"))
        asking = self.board.asking
        self.board.carry_on()
        self.assertIs(self.board.asking, asking)
        self.board.press(27)
        self.board.carry_on()
        self.assertEqual(self.board.asking.key, "r/7")

    def test_a_size_command_that_failed_asks_nothing(self):
        self.asked_for_size(size="S")
        self.board.failed = True
        self.board.carry_on()
        self.assertEqual((self.board.asking, self.board.sizing), (None, []))

    def test_with_nothing_saved_the_board_stops_waiting(self):
        self.asked_for_size()
        self.board.carry_on()
        self.assertEqual((self.board.asking, self.board.sizing), (None, []))

    def test_p_on_a_card_still_takes_an_idea(self):
        self.on_backlog()
        self.board.press(ord("p"), WIDE)
        self.type_in("a dark mode")
        self.assertEqual(self.sent(), ("size", "b/a dark mode"))

    def test_a_filter_narrows_the_list_and_its_keys_are_only_typing(self):
        self.board.tab = DELIVERY
        self.store.save(run("2", "parked", pane="w2:p1"))
        self.board.seen = None
        self.board.reload()
        self.board.press(ord("/"))
        for key in "r/1":
            self.board.press(ord(key))
        self.board.press(ord("d"))
        self.assertIsNone(self.board.asking)
        self.board.press(curses.KEY_BACKSPACE)
        self.board.press(10)
        self.assertEqual([line.run.key for line in self.board.lines(WIDE) if line.run], ["1"])
        self.assertIn("esc clear /r/1", self.board.footer().text)
        self.board.press(27)
        self.assertEqual(len([line for line in self.board.lines(WIDE) if line.run]), 2)

    def test_a_review_run_and_its_pr_wait_on_you_once(self):
        self.store.save(run("pr-7", "done", pr="u", reviewing=True))
        self.store.write(SNAPSHOT, {"repos": {}, "prs": {"polled_at": 1.0, "error": "", "items": [pr()]}})
        self.board.seen = None
        self.board.reload()
        self.assertEqual([w.ref for w in self.board.waiting()], [("#pr", "u")])

    def test_a_tab_gets_a_dot_when_something_new_needs_you_there(self):
        new = lambda: [self.board.header().spans[n - 1].text.split()[1] for n, span in enumerate(self.board.header().spans) if span.style == "row-yellow"]  # noqa: E731
        self.assertEqual(new(), [])
        self.store.save(run("3", "parked"))
        self.board.seen = None
        self.board.reload()
        self.assertEqual(new(), ["Delivery"])
        self.assertIn("Delivery 1", self.board.header().text)
        self.board.tab = DELIVERY
        self.board.header()
        self.assertEqual(new(), [])

    def test_a_pr_opened_to_the_team_leaves_delivery_for_review(self):
        self.store.save(run("5", "done", pr="u", opened=True))
        self.store.save(run("6", "done", pr="d"))
        self.board.seen = None
        self.board.reload()
        self.assertEqual({r.key for r in self.board.building()} & {"5", "6"}, {"6"})

    def test_no_prepare_key_away_from_the_backlog(self):
        self.board.tab = REVIEW
        self.assertNotIn("p prepare", self.board.footer().text)

    def test_your_turn_counts_as_waiting_on_you_and_can_be_dropped(self):
        self.store.save(Run(repo="r", key="prep-7", repo_path="/", base="main", pipeline=PIPELINE, preparing=True, your_turn=True))
        self.board.seen = None
        self.board.reload()
        self.board.tab = BACKLOG
        self.assertEqual((len(self.board.piles()[BACKLOG]), len(self.board.piles()[DELIVERY])), (1, 0))
        self.assertEqual(list(self.board.run_actions(self.board.runs[-1]).values()), ["d drop"])

    def at_gate(self):
        steps = [{"id": "tasks", "kind": "agent"}, {"id": "approve", "kind": "gate", "report": "tasks", "ask": "Are these the right tasks?", "go": "Start building"}]
        found = Run(repo="r", key="1", repo_path="/", base="main", pipeline={"name": "x", "steps": steps}, status="waiting", step=1, reason="Are these the right tasks?")
        self.store.save(found)
        (self.store.files(found) / "tasks.md").write_text("Add the flag in main.\n\nVERDICT: READY\n", encoding="utf-8")
        self.board.seen = None
        self.board.reload()
        self.board.tab = DELIVERY
        return found

    def test_a_gate_shows_what_youre_deciding(self):
        found = self.at_gate()
        text = joined(self.board.detail((found.repo, found.key), 100))
        self.assertIn("Are these the right tasks?", text)
        self.assertIn("Add the flag in main.", text)
        self.assertNotIn("VERDICT", text)

    def test_a_gate_says_what_the_work_is_for(self):
        found = self.at_gate()
        (self.store.files(found) / "brief.md").write_text("# 1: A title\n\nPeople can't greet a team.\n", encoding="utf-8")
        lines = texts(self.board.detail((found.repo, found.key), 100))
        self.assertLess(next(i for i, t in enumerate(lines) if "can't greet" in t), next(i for i, t in enumerate(lines) if "right tasks" in t))

    def test_a_long_ticket_is_cut_and_says_where_the_rest_is(self):
        found = self.at_gate()
        (self.store.files(found) / "brief.md").write_text("# 1: A title\n\n" + "line\n" * 30, encoding="utf-8")
        text = joined(self.board.detail((found.repo, found.key), 100))
        self.assertIn("more in brief.md", text)
        self.assertLess(text.count("│ line"), 10)

    def test_a_sweep_has_no_ticket_to_show(self):
        found = self.at_gate()
        found.sweeping = "docs"
        self.store.save(found)
        (self.store.files(found) / "brief.md").write_text("# k\n\nOpen tickets:\n- 1: One\n", encoding="utf-8")
        self.board.seen = None
        self.board.reload()
        self.assertNotIn("The ticket", joined(self.board.detail((found.repo, found.key), 100)))

    def test_a_gates_report_shows_once(self):
        found = self.at_gate()
        self.assertEqual(joined(self.board.detail((found.repo, found.key), 100)).count("Add the flag in main."), 1)

    def test_the_question_and_its_context_live_with_the_answer(self):
        self.at_gate()
        self.board.press(ord("a"))
        card = texts(self.board.note(100))
        self.assertLess(next(i for i, t in enumerate(card) if "right tasks" in t), next(i for i, t in enumerate(card) if "Start building" in t))

    DECISION = "## Decision\n\nWhat: Add a flag\nWhy: People asked\nBackground: Nothing parses arguments yet\nBottom line: Use argparse\nAsk: Build it this way?\n\n## Tasks\n\nLong version.\n"

    def test_the_card_is_the_brief_and_nothing_else(self):
        found = self.at_gate()
        (self.store.files(found) / "tasks.md").write_text(self.DECISION, encoding="utf-8")
        self.board.press(ord("a"))
        text = joined(self.board.note(100))
        self.assertEqual(self.board.asking.question, "Build it this way?")
        for line in ("What: Add a flag", "Why: People asked", "Background: Nothing parses", "Bottom line: Use argparse"):
            self.assertIn(line, text)
        self.assertNotIn("Long version", text)

    def test_a_brief_line_that_runs_on_is_cut(self):
        found = self.at_gate()
        (self.store.files(found) / "tasks.md").write_text("## Decision\n\nWhat: " + "word " * 200 + "\nAsk: Go?\n", encoding="utf-8")
        self.board.press(ord("a"))
        self.assertLess(joined(self.board.note(100)).count("word"), 45)

    def test_no_brief_means_no_wall_of_text(self):
        found = self.at_gate()
        (self.store.files(found) / "tasks.md").write_text("step\n" * 30, encoding="utf-8")
        self.board.press(ord("a"))
        text = joined(self.board.note(100))
        self.assertNotIn("step", text)
        self.assertIn("full report is above", text)

    MANY = "## Decision\n\nOverview: Two calls before building\n\nWhat: The name\nAsk: Call it --whisper?\nWhat: The short form\nAsk: Add -w?\n\n## Tasks\n\nLong.\n"

    def many(self):
        found = self.at_gate()
        (self.store.files(found) / "tasks.md").write_text(self.MANY, encoding="utf-8")
        self.board.press(ord("a"))
        return found

    def test_several_decisions_get_a_card_each_with_how_they_fit(self):
        self.many()
        self.assertEqual(self.board.asking.question, "1 of 2: Call it --whisper?")
        self.assertIn("Overview: Two calls before building", joined(self.board.note(100)))
        self.board.press(10)
        self.assertEqual(self.board.asking.question, "2 of 2: Add -w?")
        self.tools.workshop.assert_not_called()

    def test_agreeing_with_them_all_is_one_go(self):
        self.many()
        self.board.press(10)
        self.assertEqual(self.sent(), ("approve", "1"))

    def test_your_words_on_any_of_them_go_back_together(self):
        self.many()
        self.board.press(10)
        self.type_in("no short form")
        self.assertEqual(self.sent(), ("reject", "1", "Add -w? no short form"))

    def test_esc_keeps_your_place_in_a_series(self):
        self.many()
        self.board.press(10)
        self.board.press(27)
        self.board.press(ord("a"))
        self.assertEqual(self.board.asking.question, "2 of 2: Add -w?")

    def asked(self, reason):
        self.store.save(Run(repo="r", key="1", repo_path="/", base="main", pipeline={"name": "x", "steps": [{"id": "plan", "kind": "agent"}]}, status="waiting", reason=reason))
        self.board.seen = None
        self.board.reload()
        self.board.press(ord("a"))

    def test_an_agents_recommendation_can_be_agreed_with(self):
        self.asked("plan asks: What: Two APIs\nBottom line: Use v2\nAsk: Which one?")
        self.assertIn("› Agree", joined(self.board.note(100)))
        self.assertEqual(self.sent(), ("retry", "1", "Agreed, go with your recommendation"))

    def test_the_reviews_call_offers_its_recommendation_or_a_pass(self):
        self.store.save(Run(repo="r", key="1", repo_path="/", base="main", pipeline={"name": "x", "steps": [{"id": "ai-review", "kind": "agent"}]}, status="parked", reason="The AI review needs your call. See /ai-review.md."))
        self.board.seen = None
        self.board.reload()
        self.board.press(ord("a"))
        card = joined(self.board.note(100))
        self.assertIn("› Go with its recommendation", card)
        self.assertIn("Pass it as it is", card)
        self.assertNotIn("Run it again", card)
        self.assertEqual(self.sent(), ("retry", "1", "Agreed, go with your recommendation"))

    def test_several_questions_go_back_numbered(self):
        self.asked("plan asks: Overview: Two\nWhat: A\nBottom line: X\nAsk: One?\nWhat: B\nBottom line: Y\nAsk: Two?")
        self.board.press(10)
        self.type_in("no")
        self.assertEqual(self.sent(), ("retry", "1", "One? Agreed, go with your recommendation\nTwo? no"))

    def test_a_question_with_no_recommendation_still_needs_words(self):
        self.asked("Which one?")
        self.assertNotIn("Agree", joined(self.board.note(100)))

    def test_a_question_from_an_agent_can_be_a_brief(self):
        self.store.save(Run(repo="r", key="1", repo_path="/", base="main", pipeline={"name": "x", "steps": [{"id": "plan", "kind": "agent"}]}, status="waiting", reason="plan asks: What: Two APIs\nAsk: Which one?"))
        self.board.seen = None
        self.board.reload()
        self.board.press(ord("a"))
        self.assertEqual(self.board.asking.question, "Which one?")
        self.assertIn("What: Two APIs", joined(self.board.note(100)))

    def test_up_and_down_choose_and_typing_chooses_your_own_words(self):
        self.at_gate()
        self.board.press(ord("a"))
        self.board.press(curses.KEY_DOWN)
        self.board.press(curses.KEY_DOWN)
        self.assertIn("› Say what to change", joined(self.board.note(100)))
        self.board.press(curses.KEY_UP)
        self.board.press(curses.KEY_UP)
        self.assertIn("› Start building", joined(self.board.note(100)))
        self.type_in("rename it")
        self.assertIn("› Say what to change", joined(self.board.note(100)))

    def test_your_own_words_need_words(self):
        self.at_gate()
        self.board.press(ord("a"))
        self.board.press(curses.KEY_DOWN)
        self.board.press(curses.KEY_DOWN)
        self.board.press(10)
        self.assertIsNotNone(self.board.asking)

    def test_a_proposal_offers_do_skip_or_your_words(self):
        steps = [{"id": "sweep", "kind": "agent"}, {"id": "decide", "kind": "gate", "report": "sweep", "proposals": True, "go": "Do it", "change": "Tell the agent what to do instead"}]
        self.store.save(Run(repo="r", key="1", repo_path="/", base="main", pipeline={"name": "x", "steps": steps}, status="waiting", step=1, reason="1 of 2: Close 3?"))
        self.board.engine.proposal.return_value = "Why: Already done."
        self.board.engine._proposals.return_value = [{"action": "close", "key": "3", "why": "Already done."}]
        self.board.seen = None
        self.board.reload()
        self.board.press(ord("a"))
        text = joined(self.board.note(100))
        self.assertIn("1 of 2: Close 3?", text)
        self.assertIn("Already done.", text)
        self.assertIn("Close it", text)
        self.assertIn("Skip it", text)
        self.board.press(curses.KEY_DOWN)
        self.assertEqual(self.sent(), ("reject", "1", "n"))

    def test_a_learned_proposals_card_shows_the_runs_it_comes_from(self):
        self.question()
        self.board.engine.proposal.return_value = "Why: It keeps failing.\nFrom: 11, 12, 13"
        self.board.seen = None
        self.board.reload()
        self.board.press(ord("a"))
        self.assertIn("From: 11, 12, 13", joined(self.board.note(100)))

    def question(self, reason="1 of 2: Close 3?"):
        steps = [{"id": "sweep", "kind": "agent"}, {"id": "decide", "kind": "gate", "report": "sweep", "proposals": True}]
        found = Run(repo="r", key="1", repo_path="/", base="main", pipeline={"name": "x", "steps": steps}, status="waiting", step=1, reason=reason)
        self.store.save(found)
        self.board.engine.proposal.return_value = "Why: It's done."
        self.board.engine._proposals.return_value = [{"action": "close", "key": "3", "why": "Why."}] * 2
        self.board.seen = None
        self.board.reload()
        return found

    def test_the_next_question_opens_by_itself(self):
        self.question()
        self.board.press(ord("a"))
        self.sent()
        self.question("2 of 2: Close 4?")
        self.board.carry_on()
        self.assertEqual(self.board.asking.question, "2 of 2: Close 4?")
        self.assertEqual(self.board.typed, "")

    def test_it_waits_for_the_command_to_finish(self):
        self.question()
        self.board.press(ord("a"))
        self.sent()
        self.board.refreshing = True
        self.board.carry_on()
        self.assertIsNone(self.board.asking)
        self.assertEqual(self.board.follow, "1")

    def test_a_run_thats_done_says_so_and_moves_to_what_needs_you(self):
        self.question()
        self.board.press(ord("a"))
        self.sent()
        self.store.save(Run(repo="r", key="1", repo_path="/", base="main", pipeline=PIPELINE, status="done", landed="swept"))
        self.store.save(Run(repo="r", key="2", repo_path="/", base="main", pipeline=PIPELINE, status="waiting", reason="Next"))
        self.board.seen = None
        self.board.reload()
        self.board.carry_on()
        self.assertIsNone(self.board.asking)
        self.assertEqual(self.board.picked, ("r", "2"))
        self.assertIn("swept", self.board.footer().text)

    def test_a_failed_answer_stays_on_screen_rather_than_asking_on(self):
        self.question()
        self.tools.workshop.side_effect = ToolError("gh down")
        self.board.press(ord("a"))
        self.sent()
        self.board.carry_on()
        self.assertIsNone(self.board.asking)
        self.assertIn("gh down", joined(self.board.note(80)))

    def test_the_card_names_the_run_and_doesnt_dim_what_you_read(self):
        self.question()
        self.board.press(ord("a"))
        card = self.board.note(80)
        self.assertTrue(card[0].text.startswith("─ 1 "))
        self.assertEqual(next(line for line in card if "It's done" in line.text).style, "")

    def test_no_workspace_means_no_g(self):
        self.store.save(Run(repo="r", key="1", repo_path="/", base="main", pipeline=PIPELINE, status="waiting", reason="x"))
        self.board.seen = None
        self.board.reload()
        self.assertNotIn("g workspace", self.board.footer().text)

    def test_a_blank_answer_at_a_gate_does_what_the_box_says(self):
        self.at_gate()
        self.board.press(ord("a"))
        self.assertIn("› Start building", joined(self.board.note(80)))
        self.assertEqual(self.sent(), ("approve", "1"))

    def test_words_at_a_gate_send_it_back(self):
        self.at_gate()
        self.board.press(ord("a"))
        self.type_in("call it --whisper")
        self.assertEqual(self.sent(), ("reject", "1", "call it --whisper"))

    def test_a_question_needs_words(self):
        steps = [{"id": "plan", "kind": "agent"}]
        self.store.save(Run(repo="r", key="1", repo_path="/", base="main", pipeline={"name": "x", "steps": steps}, status="waiting", reason="Which one?"))
        self.board.seen = None
        self.board.reload()
        self.board.press(ord("a"))
        self.assertIn("› Your answer", joined(self.board.note(80)))
        self.board.press(10)
        self.assertIsNotNone(self.board.asking)
        self.type_in("the first")
        self.assertEqual(self.sent(), ("retry", "1", "the first"))

    def test_a_drop_needs_no_reason(self):
        self.stopped()
        self.board.press(ord("d"))
        self.assertEqual(self.sent(), ("drop", "1"))


class Mouse(Keys):
    def test_a_drag_catches_up_in_one_go(self):
        self.board.grab = (1, 1)
        events = iter([(0, x, 5, 0, curses.REPORT_MOUSE_POSITION) for x in range(2, 40)])
        screen = Pasted(bytes())
        screen.data = [curses.KEY_MOUSE] * 38
        with mock.patch("workshop.board.curses.getmouse", side_effect=lambda: next(events)):
            self.board.drain(screen, 120)
        self.assertEqual(self.board.reach, (39, 5))

    def test_every_queued_wheel_notch_scrolls_before_the_one_redraw(self):
        screen = Pasted(bytes())
        screen.data = [curses.KEY_MOUSE] * 3
        with mock.patch("workshop.board.curses.getmouse", return_value=(0, 5, 5, 0, curses.BUTTON5_PRESSED)), mock.patch.object(self.board, "wheel") as wheel:
            self.board.drain(screen, 120)
        self.assertEqual(wheel.call_count, 3)

    def test_a_press_on_a_row_waits_for_its_release_before_the_redraw(self):
        self.board.grab = (1, 1)
        screen = Pasted(bytes())
        with mock.patch.object(screen, "timeout") as waited:
            self.board.drain(screen, 120)
        self.assertEqual(waited.call_args_list[0], mock.call(RELEASE_WAIT))

    def test_a_frame_builds_its_list_once(self):
        with mock.patch.object(self.board, "build", wraps=self.board.build) as built:
            self.drawn()
        self.assertEqual(built.call_count, len({c.args[0] for c in built.call_args_list}))
        self.assertIsNone(self.board.framed)

    def test_a_key_during_a_drag_isnt_lost(self):
        self.board.grab = (1, 1)
        screen = Pasted(b"j")
        with mock.patch("workshop.board.curses.ungetch") as back:
            self.board.drain(screen, 120)
        back.assert_called_once_with(ord("j"))

    def test_letting_go_during_a_drag_still_copies(self):
        self.board.grab = (1, 1)
        screen = Pasted(b"")
        screen.data = [curses.KEY_MOUSE]
        with mock.patch("workshop.board.curses.getmouse", return_value=(0, 30, 5, 0, curses.BUTTON1_RELEASED)), mock.patch.object(self.board, "copy_selection") as copied:
            self.board.drain(screen, 120)
        copied.assert_called_once()

    def test_a_selected_row_keeps_its_colour_on_the_selection_background(self):
        drawn = []
        screen = mock.Mock(addnstr=lambda y, x, text, size, attr: drawn.append((text, attr)))
        line = next(line for line in deliveries([run()], [], lambda r: "", 150) if line.run)
        self.board.put(screen, 3, line, collections.defaultdict(int, {"row-": 1, "row-dim": 2}), 200, True)
        self.assertTrue(any(attr == 2 for text, attr in drawn))
        self.assertEqual(drawn[-1][1], 1)

    def test_the_header_sits_below_a_gap(self):
        self.drawn()
        self.assertEqual(self.spot("tab:0")[1], 1)

    def test_the_status_line_is_the_bottom_row_under_the_keys(self):
        self.drawn()
        rows = {y: "".join(text for _, text in parts) for y, parts in self.board.painted.items()}
        self.assertIn("not updated yet", rows[29])
        self.assertIn("q quit", rows[27])
        self.assertNotIn(28, rows)  # a gap between the keys and the status line
        self.assertNotIn(2, rows)  # the gap under the tabs stays blank

    def test_clicking_a_tab_switches_to_it_even_from_a_run(self):
        self.board.press(10)
        self.drawn()
        x, y = self.spot("tab:2")
        self.tap(x + 1, y, 119)
        self.assertEqual((self.board.tab, self.board.open), (2, None))

    def test_a_tab_switches_on_the_press_even_if_the_release_lands_elsewhere(self):
        self.drawn()
        x, y = self.spot("tab:3")
        self.board.mouse(x + 1, y, curses.BUTTON1_PRESSED, 119)
        self.assertEqual(self.board.tab, 3)
        self.board.mouse(x + 6, y + 1, curses.BUTTON1_RELEASED, 119)
        self.assertEqual(self.board.tab, 3)
        self.tools.copy.assert_not_called()

    def test_clicking_a_row_opens_it(self):
        self.drawn()
        x, y = self.spot(("r", "2"))
        self.tap(x + 40, y, 119)
        self.assertEqual(self.board.open, ("r", "2"))

    def test_a_button_does_what_its_key_does(self):
        self.board.press(10)
        self.drawn()
        x, y = self.spot("key:27")
        self.tap(x, y, 119)
        self.assertIsNone(self.board.open)

    def test_the_quit_button_leaves(self):
        self.drawn()
        x, y = self.spot(f"key:{ord('q')}")
        self.assertFalse(self.tap(x, y, 119))

    def test_clicking_nothing_does_nothing(self):
        self.drawn()
        self.assertTrue(self.tap(100, 20, 119))
        self.assertIsNone(self.board.open)

    def test_the_wheel_moves_through_rows(self):
        self.board.mouse(0, 0, curses.BUTTON5_PRESSED, 119)
        self.assertEqual(self.board.selected(self.board.lines(149)), ("r", "2"))
        self.board.mouse(0, 0, curses.BUTTON4_PRESSED, 119)
        self.assertEqual(self.board.selected(self.board.lines(149)), ("r", "1"))

    def test_arrows_and_the_wheel_scroll_a_detail_opened_full_width(self):
        self.board.open = ("r", "1")
        self.board.press(curses.KEY_DOWN, 119)
        self.board.mouse(0, 0, curses.BUTTON5_PRESSED, 119)
        self.assertEqual(self.board.offset, 1 + WHEEL)
        self.board.press(curses.KEY_UP, 119)
        self.assertEqual(self.board.offset, WHEEL)


class Selecting(Keys):
    def paint(self, width=170):
        self.board.draw(Screen(width), collections.defaultdict(int))
        return width - 1

    def test_a_drag_copies_what_was_dragged_over_and_doesnt_click(self):
        self.paint(120)
        self.board.painted[6] = [(0, "hello world")]
        self.drag((0, 6), (4, 6))
        self.tools.copy.assert_called_once_with("hello")
        self.assertIsNone(self.board.open)
        self.assertIn("Copied 5", self.board.footer().text)

    def test_a_drag_across_rows_takes_the_whole_rows_between(self):
        self.paint(120)
        self.board.painted.update({6: [(0, "first line")], 7: [(0, "middle")], 8: [(0, "last line")]})
        self.drag((6, 6), (3, 8))
        self.tools.copy.assert_called_once_with("line\nmiddle\nlast")

    def test_wide_letters_take_two_cells(self):
        self.paint(120)
        self.board.painted[6] = [(0, "日本 ok"), (8, "next")]
        self.drag((0, 6), (11, 6))
        self.tools.copy.assert_called_once_with("日本 ok next")

    def test_a_drag_upwards_works_too(self):
        self.paint(120)
        self.board.painted[6] = [(0, "hello")]
        self.drag((4, 6), (0, 6))
        self.tools.copy.assert_called_once_with("hello")

    def test_a_drag_stays_in_the_column_it_began_in(self):
        self.paint()
        edge = self.board.edge
        self.board.painted[6] = [(0, "list side"), (edge + 2, "panel side")]
        self.drag((edge + 11, 6), (0, 6), 169)
        self.tools.copy.assert_called_once_with("panel side")

    def test_the_drag_shows_as_it_goes(self):
        screen = Screen(120)
        self.board.draw(screen, collections.defaultdict(int))
        self.board.mouse(0, 6, curses.BUTTON1_PRESSED, 119)
        self.board.mouse(9, 6, curses.REPORT_MOUSE_POSITION, 119)
        self.board.draw(screen, collections.defaultdict(int))
        self.assertEqual(screen.marked, [(6, 0, 10)])

    def test_a_shaky_click_is_still_a_click(self):
        self.paint(120)
        x, y = self.spot(("r", "2"))
        self.board.mouse(x + 5, y, curses.BUTTON1_PRESSED, 119)
        self.board.mouse(x + 6, y, curses.BUTTON1_RELEASED, 119)
        self.assertEqual(self.board.open, ("r", "2"))
        self.tools.copy.assert_not_called()

    def test_dragging_over_nothing_copies_nothing(self):
        self.paint(120)
        self.board.painted = {}
        self.drag((0, 20), (5, 20))
        self.tools.copy.assert_not_called()

    def test_a_failed_copy_says_why(self):
        self.tools.copy.side_effect = ToolError("wl-copy failed")
        self.paint(120)
        self.board.painted[6] = [(0, "hello")]
        self.drag((0, 6), (4, 6))
        self.assertIn("wl-copy failed", self.board.footer().text)


class Panel(Mouse):
    def wide(self):
        self.drawn(170)
        return 169

    def test_the_selected_item_shows_beside_the_list(self):
        self.assertIn("Workflow", joined(self.board.panel(self.wide())))

    def test_a_stopped_run_explains_itself_with_no_click(self):
        self.store.save(run("1", "parked", pane="w1:p1", reason="Stuck"))
        (self.store.files(run("1")) / "plan.md").write_text("The real reason\n", encoding="utf-8")
        self.board.seen = None
        self.board.reload()
        self.assertIn("The real reason", joined(self.board.panel(self.wide())))

    def test_a_narrow_window_keeps_one_column(self):
        self.assertFalse(self.board.panelled(120))

    def test_backlog_has_no_panel(self):
        self.board.press(curses.KEY_BTAB)
        self.assertFalse(self.board.panelled(169))

    def test_a_click_selects_rather_than_opens(self):
        width = self.wide()
        x, y = self.spot(("r", "2"))
        self.tap(x + 5, y, width)
        self.assertEqual((self.board.picked, self.board.open), (("r", "2"), None))

    def test_a_stopped_run_has_its_buttons_on_the_bottom_row_only(self):
        self.store.save(run("1", "parked", pane="w1:p1"))
        self.board.seen = None
        self.board.reload()
        width = self.wide()
        self.assertNotIn("d drop", joined(self.board.panel(width)))
        self.assertIn("d drop", self.board.footer(width).text)
        spots = [region for region in self.board.regions if region[3] == f"key:{ord('d')}"]
        self.tap(spots[0][1], spots[0][0], width)
        self.assertEqual(self.board.asking.command, "drop")

    def test_a_report_shows_in_the_panel_and_esc_closes_it(self):
        path = self.store.files(run("1")) / "plan.md"
        path.write_text("The plan\n", encoding="utf-8")
        width = self.wide()
        x, y = self.spot(("#file", str(path)))
        self.tap(x, y, width)
        self.assertIn("The plan", joined(self.board.panel(width)))
        self.assertIn("r/1", joined(self.board.lines(width)))
        self.board.press(27, width)
        self.assertEqual(self.board.viewing, "")

    def test_tab_leaves_the_report(self):
        self.board.viewing = "x"
        self.board.press(ord("\t"), 169)
        self.assertEqual(self.board.viewing, "")

    def test_moving_on_leaves_the_report(self):
        self.board.viewing = "x"
        self.board.press(curses.KEY_DOWN, 169)
        self.assertEqual(self.board.viewing, "")

    def test_the_wheel_over_the_panel_scrolls_it(self):
        width = self.wide()
        self.board.mouse(160, 10, curses.BUTTON5_PRESSED, width)
        self.assertEqual((self.board.side, self.board.selected(self.board.lines(width))), (3, ("r", "1")))


class OpenLead(unittest.TestCase):
    SPACES = {"result": {"workspaces": [{"workspace_id": "w2", "label": "workshop"}]}}

    def test_goes_back_to_an_open_lead_tab(self):
        tabs = {"result": {"tabs": [{"tab_id": "w2:t1", "label": "Dashboard"}, {"tab_id": "w2:t2", "label": "Lead"}]}}
        with mock.patch.object(Tools, "open_board"), mock.patch("workshop.tools.run_json", side_effect=[self.SPACES, tabs]), mock.patch("workshop.tools.run") as called:
            Tools().open_lead(Path("/nowhere"))
        called.assert_called_once_with("herdr", "tab", "focus", "w2:t2")

    def test_opens_a_tab_that_keeps_its_model_and_picks_up_the_last_talk(self):
        tabs = {"result": {"tabs": [{"tab_id": "w2:t1", "label": "Dashboard"}]}}
        made = {"result": {"root_pane": {"pane_id": "w2:p5"}}}
        with tempfile.TemporaryDirectory() as folder:
            home, lead = Path(folder), Path(folder) / "state" / "lead"
            (home / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(lead))).mkdir(parents=True)
            (home / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(lead)) / "a.jsonl").write_text("{}")
            with mock.patch.object(Tools, "open_board"), mock.patch("workshop.tools.run_json", side_effect=[self.SPACES, tabs, made]) as asked, mock.patch("workshop.tools.run") as called, mock.patch("workshop.tools.Path.home", return_value=home), mock.patch("workshop.tools.permission_mode", return_value="auto"):
                Tools().open_lead(lead)
            self.assertIn("lead engineer", (lead / "CLAUDE.md").read_text())
            kept = json.loads((lead / ".claude" / "settings.local.json").read_text())
            typed = shlex.split(called.call_args.args[4])
            flag = json.loads(Path(typed[2]).read_text())
        self.assertEqual((kept["model"], kept["permissions"]["defaultMode"], kept["allowedMcpServers"]), ("opus", "auto", []))
        self.assertIn("Bash(git push --force*)", kept["permissions"]["deny"])
        self.assertIn("mcp__*", kept["permissions"]["deny"])
        self.assertIn(f"Edit(/{lead}/.claude/settings*.json)", kept["permissions"]["deny"])
        self.assertEqual(kept["permissions"]["additionalDirectories"], [str(lead.parent), f"{home}/.config/workshop", f"{home}/.herdr/worktrees"])
        asked.assert_called_with("herdr", "tab", "create", "--workspace", "w2", "--cwd", str(lead), "--label", "Lead", "--focus")
        self.assertEqual(called.call_args.args[:4], ("herdr", "pane", "run", "w2:p5"))
        self.assertEqual((typed[:2], typed[3:]), (["claude", "--settings"], ["--continue"]))
        self.assertIn("Bash(git push --force*)", flag["permissions"]["deny"])

    def test_the_tab_takes_the_connectors_named_for_it(self):
        tabs = {"result": {"tabs": []}}
        made = {"result": {"root_pane": {"pane_id": "w2:p5"}}}
        with tempfile.TemporaryDirectory() as folder:
            lead = Path(folder) / "lead"
            with mock.patch.object(Tools, "open_board"), mock.patch("workshop.tools.run_json", side_effect=[self.SPACES, tabs, made]), mock.patch("workshop.tools.run") as called, mock.patch("workshop.tools.Path.home", return_value=Path(folder)):
                Tools().open_lead(lead, ["https://api.slite.com/mcp", "slack"])
            kept = json.loads((lead / ".claude" / "settings.local.json").read_text())
            flag = json.loads(Path(shlex.split(called.call_args.args[4])[2]).read_text())
        for settings in (kept, flag):
            self.assertEqual(settings["allowedMcpServers"], [{"serverUrl": "https://api.slite.com/mcp"}, {"serverName": "slack"}])
            self.assertNotIn("mcp__*", settings["permissions"]["deny"])
            self.assertIn("Bash(git push --force*)", settings["permissions"]["deny"])

    def test_the_tab_lifts_the_denies_you_allow(self):
        tabs = {"result": {"tabs": []}}
        made = {"result": {"root_pane": {"pane_id": "w2:p5"}}}
        with tempfile.TemporaryDirectory() as folder:
            lead = Path(folder) / "lead"
            with mock.patch.object(Tools, "open_board"), mock.patch("workshop.tools.run_json", side_effect=[self.SPACES, tabs, made]), mock.patch("workshop.tools.run") as called, mock.patch("workshop.tools.Path.home", return_value=Path(folder)):
                Tools().open_lead(lead, [], ["gh pr merge", "restore"])
            kept = json.loads((lead / ".claude" / "settings.local.json").read_text())
            flag = json.loads(Path(shlex.split(called.call_args.args[4])[2]).read_text())
        for settings in (kept, flag):
            deny = settings["permissions"]["deny"]
            self.assertFalse([rule for rule in deny if "gh pr merge" in rule or "restore" in rule])
            self.assertIn("Bash(gh pr close *)", deny)
            self.assertIn("Bash(git push --force*)", deny)

    def test_the_tab_keeps_your_login_whatever_agents_get(self):
        tabs = {"result": {"tabs": []}}
        made = {"result": {"root_pane": {"pane_id": "w2:p5"}}}
        with tempfile.TemporaryDirectory() as folder:
            lead = Path(folder) / "lead"
            with mock.patch.object(Tools, "open_board"), mock.patch("workshop.tools.run_json", side_effect=[self.SPACES, tabs, made]), mock.patch("workshop.tools.run") as called, mock.patch("workshop.tools.Path.home", return_value=Path(folder)):
                Tools("agent-token-for-tests").open_lead(lead)
            written = [(lead / ".claude" / "settings.local.json").read_text(), Path(shlex.split(called.call_args.args[4])[2]).read_text()]
        for text in written:
            self.assertNotIn("env", json.loads(text))
            self.assertNotIn("agent-token-for-tests", text)

    def test_a_first_talk_starts_fresh(self):
        tabs = {"result": {"tabs": []}}
        made = {"result": {"root_pane": {"pane_id": "w2:p5"}}}
        with tempfile.TemporaryDirectory() as folder:
            with mock.patch.object(Tools, "open_board"), mock.patch("workshop.tools.run_json", side_effect=[self.SPACES, tabs, made]), mock.patch("workshop.tools.run") as called, mock.patch("workshop.tools.Path.home", return_value=Path(folder)):
                Tools().open_lead(Path(folder) / "lead")
        self.assertNotIn("--continue", called.call_args.args[4])


class OpenBoard(unittest.TestCase):
    def test_asks_herdr_to_move_it_first_and_a_failure_is_harmless(self):
        with mock.patch("workshop.tools.socket.socket") as made:
            Tools()._to_top("w3")
            sent = json.loads(made.return_value.__enter__.return_value.sendall.call_args.args[0])
            self.assertEqual((sent["method"], sent["params"]), ("workspace.move", {"workspace_id": "w3", "insert_index": 0}))
            made.return_value.__enter__.return_value.connect.side_effect = OSError("no server")
            Tools()._to_top("w3")

    def test_goes_back_to_an_open_board(self):
        spaces = {"result": {"workspaces": [{"workspace_id": "w1", "label": "repo"}, {"workspace_id": "w2", "label": "workshop"}]}}
        with mock.patch("workshop.tools.run_json", return_value=spaces), mock.patch("workshop.tools.run") as called:
            Tools().open_board()
        called.assert_called_once_with("herdr", "workspace", "focus", "w2")

    def test_opens_one_when_there_is_none(self):
        answers = [{"result": {"workspaces": []}}, {"result": {"workspace": {"workspace_id": "w3"}, "tab": {"tab_id": "w3:t1"}, "root_pane": {"pane_id": "w3:p1"}}}]
        with mock.patch("workshop.tools.run_json", side_effect=answers), mock.patch("workshop.tools.run") as called, mock.patch.object(Tools, "_to_top") as top:
            Tools().open_board()
        top.assert_called_once_with("w3")
        called.assert_any_call("herdr", "tab", "rename", "w3:t1", "Dashboard")
        self.assertEqual(called.call_args.args[:3], ("herdr", "pane", "run"))
        self.assertTrue(called.call_args.args[4].startswith("exec ") and called.call_args.args[4].endswith("workshop board"))


if __name__ == "__main__":
    unittest.main()


class Pulse(unittest.TestCase):
    NOW = 10_000.0

    def test_a_command_shows_its_last_lines_and_their_age(self):
        lines = pulse("command", self.NOW, self.NOW - 90, ("collected 12 items", "tests/a.py ...."))
        self.assertEqual([line.text.strip() for line in lines], ["output 1m ago", "collected 12 items", "tests/a.py ...."])
        self.assertEqual(lines[0].style, "dim")

    def test_a_quiet_agent_shows_in_yellow(self):
        self.assertEqual(pulse("agent", self.NOW, self.NOW - 11 * 60)[0].spans[0].style, "yellow")
        self.assertEqual(pulse("agent", self.NOW, self.NOW - 30)[0].text, "agent last active 30s ago")

    def test_each_check_has_its_state_age_and_link(self):
        checks = ({"name": "test", "state": "IN_PROGRESS", "link": "https://ci/1", "since": self.NOW - 21 * 60}, {"name": "lint", "state": "FAILURE", "link": "https://ci/2", "since": self.NOW - 60})
        stuck, failed = pulse("ci", self.NOW, checks=checks)
        self.assertIn("https://ci/1", stuck.text)
        self.assertEqual((stuck.spans[1].style, failed.spans[1].style), ("yellow", "red"))

    def test_the_lines_sit_under_the_running_step(self):
        run = Run(repo="r", key="DE-1", repo_path="/r", base="main", pipeline={"steps": [{"id": "qa", "kind": "command"}, {"id": "ci", "kind": "ci"}]})
        shown = [line.text for line in timeline(run, [], (), 100, now=self.NOW, alive=[Line([Span("output 5s ago")])])]
        self.assertTrue(shown[0].strip().startswith("◐ qa"))
        self.assertIn("output 5s ago", shown[1])
