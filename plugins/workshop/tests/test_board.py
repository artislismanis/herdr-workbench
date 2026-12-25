import isolation  # noqa: F401
import curses
import json
import os
import re
import shlex
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import workshop.engine  # noqa: E402,F401  # first, or the next imports form a cycle when run alone
from workshop.board import Board  # noqa: E402
from workshop.boardview import FILE_NOTES, home_step, pulse, timeline, Line, Span, ago, backlog, waiting, block, cell, clean, columns, deliveries, drill, first_line, full_pile, now_view, operations, limit_style, doing, WORDS, next_move, pull,pull_status, pull_story, pulls, recent, refs, run_item, run_style, stage_groups, stage_state, stale, timeline, to_go, usage_line, usage_view, working  # noqa: E402
from workshop.engine_base import MERGE_HEADS, MERGES, YOUR_REVIEW_FILES, SIDE_FILES  # noqa: E402
from workshop.store import HERDR, Run, Store  # noqa: E402
from workshop.tools import Tools  # noqa: E402
from board_fakes import PIPELINE, WIDE, event, joined, pr, run, texts  # noqa: E402


class LeadOnUsage(unittest.TestCase):
    NOW = datetime(2026, 11, 23, 12, tzinfo=UTC).timestamp()

    def test_the_usage_tab_shows_what_the_lead_agent_did_this_week(self):
        events = [
            {"at": "2026-11-23T10:00:00Z", "type": "spent", "step": "operator", "usd": 0.25, "key": "1"},
            {"at": "2026-11-23T10:00:00Z", "type": "spent", "step": "operator", "usd": 0.5, "key": "1"},
            {"at": "2026-11-23T10:00:01Z", "type": "lead_left", "suggest": "Merge them yourself.", "key": "DE-1"},
            {"at": "2026-11-22T09:00:00Z", "type": "lead_answered", "rule": "Profile: dev", "key": "DE-2"},
            {"at": "2026-11-01T09:00:00Z", "type": "lead_answered", "rule": "Old", "key": "DE-3"},
            {"at": "2026-11-23T11:00:00Z", "type": "lead_retried", "step": "qa", "why": "A test hung once.", "key": "DE-4"},
        ]
        text = joined(usage_view([], events, None, self.NOW))
        self.assertIn("This week 1 answered, 1 retried, 1 left for you   $0.75 today", text)
        self.assertIn("DE-4  retried qa: A test hung once.", text)
        self.assertIn("DE-1  left for you, suggests: Merge them yourself.", text)
        self.assertNotIn("DE-3", text)

class Names(unittest.TestCase):
    def test_a_stop_says_what_you_do_about_it(self):
        self.assertEqual((run(stands="wait").label, run(stands="stop").label), ("held", "held"))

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
        lines = texts(drill(run(stands="finished", landed="dropped", step=1), [], "", "", "/f", 80))
        self.assertTrue(any(t.startswith("◐ verify") for t in lines))

    def test_a_wait_after_leaving_draft_doesnt_claim_the_branch_was_updated(self):
        entry = {"approved": "abc1234def", "branch": "main"}
        for extra, said in (({"ready": True}, "marked ready"), ({}, "brought up to date with main")):
            lines = texts(drill(run(), [], "", "", "/f", 80, merging=entry | extra))
            self.assertIn(f"Merging once checks pass at abc1234, {said}", lines)

    def test_a_merge_order_shows_in_the_detail(self):
        lines = texts(drill(run(merge_after="DE-1 has built in both targets."), [], "", "", "/f", 80))
        self.assertIn("Merge only after: DE-1 has built in both targets.", lines)

    def test_a_dropped_run_shows_where_it_stopped(self):
        found = run(stands="finished", landed="dropped", step=1)
        self.assertEqual([stage_state(found, g)[0] for g in stage_groups(found.pipeline["steps"])][:2], ["●", "◐"])

    def test_the_step_strip_shows_where_a_run_is(self):
        marks = lambda found: [stage_state(found, g)[0] for g in stage_groups(found.pipeline["steps"])]  # noqa: E731
        self.assertEqual(marks(run(step=1))[:3], ["●", "◐", "○"])
        self.assertEqual(marks(run(stands="finished", step=3))[:3], ["●", "●", "●"])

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
        lines = deliveries([run("1"), run("2", "stop", reason="It broke"), run("3", "wait", reason="Which API?")], [], lambda r: "Title", WIDE)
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
        runs = [run(str(n), "finished", landed="closed") for n in range(1, 8)]
        events = [{**event("landed", str(n)), "at": f"2026-10-0{n}T00:00:00Z"} for n in range(1, 8)]
        now = datetime(2026, 10, 7, 12, tzinfo=UTC).timestamp()
        self.assertEqual([line.run.key for line in deliveries(runs, events, lambda r: "", WIDE, now, expanded=True) if line.run], ["7"])
        self.assertEqual([line.run.key for line in deliveries(runs, events, lambda r: "", WIDE, now, keep_hours=72, expanded=True) if line.run], ["7", "6", "5"])

    def test_rows_stay_inside_the_width(self):
        lines = deliveries([run(reason="x" * 300, stands="stop")], [], lambda r: "y" * 300, 120)
        self.assertLessEqual(max(columns(line.text) for line in lines if line.run), 120)

    def test_the_log_leaves_out_cost_lines_and_marks_trouble(self):
        lines = recent([event("spent", step="plan"), event("stop")], 10)
        self.assertEqual(lines[-1].style, "red")
        self.assertNotIn("spent", joined(lines))

    def test_the_latest_activity_comes_first(self):
        events = [event("claimed"), event("step", step="plan", state="done"), event("finished")]
        lines = texts(recent(events, 10))
        self.assertIn("finished", lines[-3])
        self.assertIn("claimed", lines[-1])

    def test_nothing_yet(self):
        self.assertIn("No work items picked up yet.", joined(deliveries([], [], lambda r: "", WIDE)))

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
        events = [{"type": "held", "held_as": "stop", "repo": "r", "key": k, "at": self.stamp(start)} for k in ("1", "2")]
        lines = [line for line in deliveries([run("1", "stop"), run("2")], events, lambda r: "", WIDE, start + 5 * 3600) if line.run]
        ages = {line.run.key: next(span.style for span in line.spans if span.text.strip() == "5h") for line in lines}
        self.assertEqual(ages, {"1": "yellow", "2": "dim"})

    def test_a_talk_leaves_the_wait_as_long_as_it_was(self):
        start = datetime(2026, 11, 9, 8).timestamp()
        events = [{"type": "held", "held_as": "stop", "repo": "r", "key": "1", "at": self.stamp(start)}, {"type": "intervened", "repo": "r", "key": "1", "at": self.stamp(start + 4 * 3600), "what": "talk", "step": "plan"}]
        stopped = run("1", "stop")
        for lines in (deliveries([stopped], events, lambda r: "", WIDE, start + 5 * 3600), now_view([stopped], [], lambda pr: None, lambda r: "", [], events, start + 5 * 3600, WIDE)):
            self.assertIn("5h", next(line for line in lines if line.run).text)
        self.assertEqual(waiting([stopped], [], lambda r: False, events)[0].since, self.stamp(start))
        self.assertEqual([line.text.split()[-1] for line in recent(events, 5)], ["held"])

    def test_a_run_waiting_on_reviewers_names_you_as_its_author(self):
        line = next(line for line in deliveries([run(stands="finished", pr="u", opened=True)], [], lambda r: "", WIDE) if line.run)
        self.assertNotIn("reviewers", line.text)

    def test_a_run_row_shows_its_prs_ci(self):
        line = next(line for line in deliveries([run(pr="u")], [], lambda r: "", WIDE, ci=lambda url: "FAILURE") if line.run)
        self.assertEqual(line.spans[-1].style, "red")
        self.assertEqual(next(line for line in deliveries([run()], [], lambda r: "", WIDE) if line.run).spans[-1].text, " ")

class Drill(unittest.TestCase):
    def test_a_staged_timeline_starts_under_a_heading(self):
        staged = run(stands="finished", step=3, reviewing=True, pr="u")
        staged.pipeline = {"name": "x", "steps": [{"id": "qa", "kind": "command", "stage": "Test"}, {"id": "ai-review", "kind": "agent", "stage": "Review"}]}
        lines = texts(timeline(staged, [], ("/f/work-item.md",), 100))
        self.assertTrue(lines[0].startswith(" PR   done"))

    def test_a_stage_whose_step_failed_says_so(self):
        staged = run(stands="finished", step=2, reviewing=True, pr="u")
        staged.pipeline = {"name": "x", "steps": [{"id": "qa", "kind": "command", "stage": "Test"}, {"id": "ai-review", "kind": "agent", "stage": "Review"}]}
        lines = texts(timeline(staged, [event("step", step="qa", state="done", verdict="FAILED")], (), 100))
        self.assertTrue(any(t.startswith(" Test   done with findings") for t in lines))

    def test_a_checked_verdict_is_solid_an_agents_hollow_and_yours_unmarked(self):
        staged = run(stands="finished", step=4)
        staged.pipeline = {"name": "x", "steps": [{"id": "qa", "kind": "command"}, {"id": "ai-review", "kind": "agent"}, {"id": "build", "kind": "agent"}, {"id": "approve", "kind": "gate"}]}
        done = [event("step", step=s, state="done", verdict=v) for s, v in (("qa", "PASS"), ("ai-review", "PASS"), ("build", ""), ("approve", "APPROVED"))]
        lines = texts(timeline(staged, done, (), 100))
        self.assertTrue(any("qa" in t and "◆ PASS" in t for t in lines))
        self.assertTrue(any("ai-review" in t and "◇ PASS" in t for t in lines))
        self.assertTrue(any("build" in t and "◆" not in t and "◇" not in t for t in lines))
        self.assertTrue(any("approve" in t and "APPROVED" in t and "◆" not in t and "◇" not in t for t in lines))

    def test_a_round_sent_back_shows_who_sent_it_and_why(self):
        started = event("step", step="plan", state="running")
        events = [started, event("sent_to", step="plan", sender="verify", verdict="CHANGES_NEEDED"), started]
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
        gated = run(step=1, stands="wait")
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
        steps = [{"id": "a", "kind": "agent", "prompt": "build.md", "stage": "Build"}, {"id": "b", "kind": "agent", "prompt": "ai-review.md", "stage": "Build"}]
        staged = run(step=0, stands="stop")
        staged.pipeline = {"name": "x", "steps": steps}
        lines = texts(drill(staged, [], "", "", "/f", 90, ("/f/a.md", "/f/notes.json", "/f/work-item.md"), ("a.md", "## Findings\n- Broken\n")))
        self.assertTrue(any(t.startswith(" │   ┌ Findings") for t in lines))
        last = next(t for t in lines if "notes.json" in t)
        self.assertTrue(last.startswith("     "))
        self.assertNotIn("│", last)

    def test_a_flat_pipeline_has_no_tree(self):
        where = texts(drill(run(), [], "", "", "/f", 80))
        self.assertFalse(any(t.startswith(("│", "├", "└")) for t in where))

    def test_a_stage_shows_its_status_and_total(self):
        steps = [{"id": "a", "kind": "agent", "stage": "Build"}, {"id": "b", "kind": "agent", "stage": "Build"}, {"id": "c", "kind": "agent", "stage": "Test"}]
        staged = run(step=2, stands="stop")
        staged.pipeline = {"name": "x", "steps": steps}
        spent = [event("claimed", at="2026-10-31T12:00:00Z"), event("step", step="a", state="done", at="2026-10-31T12:01:00Z"), event("spent", step="a", minutes=1.0, usd=0.1), event("step", step="b", state="done", at="2026-10-31T12:03:00Z"), event("spent", step="b", minutes=2.0, usd=0.2, at="2026-10-31T12:03:00Z")]
        lines = drill(staged, spent, "", "", "/f", 80)
        build = next(line for line in lines if line.text.startswith(" Build "))
        test = next(line for line in lines if line.text.startswith(" Test "))
        self.assertEqual(build.text, " Build   done   3m  $0.30")
        self.assertEqual((build.spans[0].style, test.spans[0].style), ("on-green", "on-red"))
        self.assertIn("held", test.text)

    def test_a_pipeline_without_stages_shows_plain_steps(self):
        lines = texts(drill(run(), [], "", "", "/f", 80))
        self.assertNotIn("Build", lines)
        self.assertTrue(any(t.startswith("○ ") or t.startswith("◐ ") for t in lines))

    def test_a_stopped_run_says_why_and_what_next(self):
        lines = texts(drill(run(stands="stop", reason="word " * 40), [], "", "workshop resume 1", "/f", 40))
        self.assertTrue(all(len(t) <= 40 for t in lines[2:6]))
        self.assertIn("Then: workshop resume 1", lines)

    def test_long_text_wraps_rather_than_cuts(self):
        lines = drill(run(pr="https://github.com/o/r/pull/" + "1" * 80), [], "A very long title " * 8, "", "/f", 40)
        self.assertTrue(all(columns(line.text) <= 40 for line in lines[:8]))
        self.assertIn("A very long title", joined(lines))
        self.assertEqual(joined(lines[:9]).count("title"), 8)

    def test_a_stopped_step_shows_its_report(self):
        lines = drill(run(stands="stop"), [], "", "", "/f", 80, stopped=("verify.md", "## Needs you\nIs this right?"))
        self.assertIn("Is this right?", joined(lines[:6]))

    report = "# Review\n\n## Findings\n- Nothing was built.\n\n## Needs you\n- Is an empty change right?\n\nVERDICT: CHANGES_NEEDED\n"

    def stopped_view(self, **fields):
        return drill(run(stands="stop", step=1, reason="Ran out of rounds", **fields), [], "T", "", "/f", 90, ("/f/verify.md", "/f/verify-1.md", "/f/verify-2.md", "/f/work-item.md"), ("verify.md", self.report))

    def test_needs_you_comes_before_the_steps(self):
        where = texts(self.stopped_view())
        self.assertLess(where.index("  - Is an empty change right?"), where.index("─ Workflow " + "─" * 77))

    def test_subheadings_stay_in_their_section(self):
        text = "## Findings\n### Critical\n- Broken\n## Needs you\n- Decide\n"
        self.assertIn("Broken", joined(drill(run(stands="stop", step=1), [], "", "", "/f", 90, ("/f/verify.md",), ("verify.md", text))))

    def test_a_narrow_panel_keeps_the_report_in_view(self):
        row = next(line for line in self.stopped_view_at(56) if line.text.startswith("◐ verify"))
        self.assertLessEqual(columns(row.text), 56)
        self.assertIn("+2 older", row.text)

    def stopped_view_at(self, width):
        return drill(run(stands="stop", step=1, reason="R"), [], "T", "", "/f", width, ("/f/verify.md", "/f/verify-1.md", "/f/verify-2.md"), ("verify.md", self.report))

    def test_a_report_without_needs_you_falls_back_to_the_reason(self):
        lines = drill(run(stands="stop", reason="Timed out"), [], "", "", "/f", 80, stopped=("plan.md", "No headings here"))
        self.assertIn("  Timed out", texts(lines))

    def test_nothing_under_needs_you_counts_as_empty(self):
        text = "## Needs you\nNothing.\n"
        self.assertIn("  Timed out", texts(drill(run(stands="stop", reason="Timed out"), [], "", "", "/f", 80, stopped=("plan.md", text))))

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
        lines = drill(run(stands="stop", step=1), [], "", "", "/f", 90, ("/f/verify.md", "/f/verify-2.md"), earlier=True)
        self.assertIn("round 2", next(line.text for line in lines if "verify-2.md" in line.text))

    def test_work_item_files_say_what_they_are(self):
        self.assertIn("work item", joined(self.stopped_view()))

    def test_a_dropped_run_still_shows_why_it_stopped(self):
        lines = drill(run(stands="finished", landed="dropped", step=1), [], "", "", "/f", 90, ("/f/verify.md",), ("verify.md", self.report))
        self.assertIn("Nothing was built", joined(lines))

    def test_earlier_rounds_expand_newest_first(self):
        lines = drill(run(stands="stop", step=1), [], "", "", "/f", 90, ("/f/verify.md", "/f/verify-1.md", "/f/verify-2.md"), earlier=True)
        rows = [line.path for line in lines if line.path]
        self.assertEqual(rows, ["/f/verify.md", "/f/verify-2.md", "/f/verify-1.md"])

    def test_the_work_item_leads_the_steps_and_notes_sit_under_the_last_agent(self):
        where = texts(self.stopped_view_with_notes())
        work_item = next(i for i, t in enumerate(where) if "work-item.md" in t)
        note = next(i for i, t in enumerate(where) if "notes.json" in t)
        self.assertTrue(where[work_item].lstrip("● ").startswith("work item"))
        self.assertLess(work_item, next(i for i, t in enumerate(where) if t.startswith("◐ verify")))
        self.assertGreater(note, next(i for i, t in enumerate(where) if t.startswith("◐ verify")))
        self.assertFalse(any("Work item and notes" in t for t in where))

    def stopped_view_with_notes(self):
        return drill(run(stands="stop", step=1), [], "T", "", "/f", 90, ("/f/verify.md", "/f/notes.json", "/f/work-item.md"), ("verify.md", self.report))

    def test_a_work_item_stage_heads_the_work_item_and_counts_in_the_strip(self):
        staged = run(stands="finished", step=3)
        staged.pipeline = {**PIPELINE, "work_item_stage": "Intake"}
        where = texts(drill(staged, [], "T", "", "/f", 90, ("/f/work-item.md",)))
        self.assertTrue(any(t.startswith(" Intake   done") for t in where))


    def test_each_file_sits_with_the_step_that_wrote_it(self):
        done = run(stands="finished", step=3)
        events = [event("step", step="plan", state="running"), event("answered", step="plan"), event("step", step="verify", state="running")]
        files = ("/f/work-item.md", "/f/answers.md", "/f/rework-plan.md")
        where = texts(drill(done, events, "T", "", "/f", 90, files))
        at = lambda name: next(i for i, t in enumerate(where) if name in t)  # noqa: E731
        plan, verify, pr = (next(i for i, t in enumerate(where) if t.lstrip("●◐○✗ ").startswith(step)) for step in ("plan", "verify", "pr"))
        self.assertLess(at("work-item.md"), plan)
        self.assertTrue(plan < at("answers.md") < verify)
        self.assertGreater(at("rework-plan.md"), pr)

    def test_unpriced_cost_is_labelled(self):
        self.assertIn("unpriced", joined(drill(run(), [event("spent", step="plan", minutes=1.0, usd=None)], "", "", "/f", 80)))

class PendingMerge(unittest.TestCase):
    URL = "https://github.com/o/r/pull/7"

    def test_a_merge_waiting_for_checks_shows_on_its_pr_and_its_run(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = Store(Path(tmp.name))
        store.save(run("7", "finished", pr=self.URL))
        store.write("merging.json", {self.URL: {"approved": "abc1234def", "branch": "main"}})
        engine = mock.Mock(store=store, **{"handover.return_value": "", "reviewable.return_value": False, "budget.return_value": None, "replies.return_value": []})
        board = Board(engine, {"repos": {}}, lambda: 500.0)
        board.snapshot = {"prs": {"items": [pr(self.URL, mine=True)]}}
        board.reload()
        said = "Merging once checks pass at abc1234, brought up to date with main"
        self.assertIn(said, texts(board.detail(("r", "7"), WIDE)))
        self.assertIn(said, texts(board.detail(("#pr", self.URL), WIDE)))
        store.write("merging.json", {})
        board.reload()
        self.assertNotIn(said, texts(board.detail(("r", "7"), WIDE)))


class WatchNote(unittest.TestCase):
    URL = "https://github.com/o/r/pull/7"

    def board(self, *events):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = Store(Path(tmp.name))
        runs = [run("7", "finished", pr=self.URL), run("ci-7", "finished", pr=self.URL, fixing=True, landed="green"), run("conflict-7", "finished", pr=self.URL, fixing=True, resolving=True, landed="green"), run("ci-8", "finished", pr="other", fixing=True, landed="green"), run("reply-7", "finished", pr=self.URL, replying=True, replied=True)]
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

    def test_a_reply_runs_push_is_no_fix_to_list(self):
        self.assertFalse(any("Watch" in line for line in self.board(("reply-7", {"commit": "a" * 40}))))

class HerdrNotice(unittest.TestCase):
    def status(self, reason, missing=()):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = Store(Path(tmp.name))
        store.write(HERDR, {"reason": reason})
        store.write("workshop-update.json", {"missing": list(missing)})
        engine = mock.Mock(store=store)
        engine.throttle.hold_new.return_value = ""
        engine.throttle.pace.return_value = {}
        board = Board(engine, {"repos": {}}, lambda: 500.0)
        board.runs, board.snapshot = [], {}
        board.meter = mock.Mock(read=mock.Mock(return_value=None))
        return board.status().text

    def test_the_status_line_says_herdr_is_silent_until_it_answers(self):
        self.assertIn("herdr isn't answering", self.status("herdr agent get ran past 10 seconds"))
        self.assertNotIn("herdr isn't answering", self.status(""))

    def test_the_status_line_says_how_far_behind_workshop_is(self):
        self.assertIn("workshop is 2 behind", self.status("", ["Fix b", "Fix a"]))
        self.assertNotIn("behind", self.status(""))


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
        found = lambda hours: [line.pr["url"] for line in pulls({"prs": {"polled_at": 1.0, "error": "", "items": items}}, WIDE, now=now, keep_hours=hours, expanded=True) if line.pr]  # noqa: E731
        self.assertEqual(found(24), ["m2"])
        self.assertEqual(found(72), ["m2", "m1"])

    def test_groups_by_whose_move_it_is(self):
        lines = pulls({"prs": {"polled_at": 1.0, "error": "", "items": [pr("a", "others", True), pr("b"), pr("c", "done", True)]}}, WIDE, expanded=True)
        self.assertEqual([line.pr["url"] for line in lines if line.pr], ["b", "a", "c"])
        self.assertIn("Needs you 1", joined(lines))
        self.assertIn("Done lately 1", joined(pulls({"prs": {"polled_at": 1.0, "error": "", "items": [pr("c", "done", True)]}}, WIDE)))

    def test_a_row_says_whose_it_is(self):
        mine, theirs = self.rows(pr("a", mine=True, state="approved"), pr("b"))
        self.assertEqual((mine.text[1], theirs.text[1]), ("⌕", "⌕"))
        self.assertEqual(next(span for span in mine.spans if "you" in span.text.split()).style, mine.spans[1].style)
        self.assertEqual(next(span for span in theirs.spans if "them" in span.text).style, theirs.spans[1].style)
        self.assertNotEqual(mine.spans[1].style, theirs.spans[1].style)

    def test_long_names_cut_the_title_and_keep_the_age_and_ci_dot(self):
        url = "https://github.com/o/herdr-workshop/pull/1112"
        found = run("1099", "finished", pr=url)
        found.repo = "herdr-workshop"
        row = next(line for line in deliveries([found], [], lambda r: "T" * 90, 56) if line.run)
        self.assertIn("herdr-workshop/1099 #1112", row.text)
        self.assertLessEqual(columns(row.text), 54)
        self.assertEqual(row.spans[-1].text, "●")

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
        for found in (run(stands="working"), run(stands="stop"), run(stands="wait"), run(stands="finished", pr="u"), run(stands="finished", pr="u", landed="merged"), run(stands="finished", pr="u", landed="merged", deployed="prod"), run(stands="finished", landed="dropped"), run(stands="finished", pr="u", reviewing=True, reviewed="a", posted="a")):
            self.assertIn(doing(found), WORDS)
        self.assertEqual(doing(run(stands="finished", pr="u", landed="merged", deployed="prod")), "done")
        self.assertEqual(doing(run(stands="finished", pr="u", deployed="preprod")), "preprod")
        self.assertEqual(doing(run(stands="working", pr="u", deployed="preprod")), "working")
        self.assertEqual(doing(run(stands="working", pr="u", deployed="preprod", wake_at=9.0)), "waiting")
        self.assertEqual(doing(run(stands="finished", pr="u", opened=True)), "waiting")

    def test_waiting_on_you_says_what_you_do_next(self):
        moves = {("needs review", False): "review", ("re-review requested", False): "review", ("changes requested", True): "respond", ("re-review", True): "respond", ("checks failing", True): "fix", ("approved", True): "merge"}
        for (state, mine), word in moves.items():
            self.assertEqual(pull_status(pr(state=state, mine=mine), None)[0], word)

    def test_every_status_of_yours_under_needs_you_says_what_next(self):
        for state in ("changes requested", "comments to address", "checks failing", "re-review", "approved"):
            self.assertIn("▌ Next", joined(pull_story(pr(mine=True, state=state), None, "", "", "", [], WIDE)))

    def test_needs_you_is_in_the_order_to_clear_it(self):
        items = [pr("new"), pr("theirs", state="re-review"), pr("feedback", mine=True, state="changes requested"), pr("ask", mine=True, state="re-review"), pr("merge", mine=True, state="approved"), pr("old", updated="2026-10-01T10:00:00Z"), pr("stopped"), pr("waits"), pr("draft")]
        runs = {"stopped": run("pr-1", "stop", pr="stopped", reviewing=True), "waits": run("pr-2", "wait", pr="waits", reviewing=True), "draft": run("pr-3", "finished", pr="draft", reviewing=True)}
        lines = pulls({"prs": {"error": "", "items": items}}, WIDE, lambda p: runs.get(p["url"]))
        self.assertEqual([line.pr["url"] for line in lines if line.pr], ["stopped", "waits", "draft", "merge", "feedback", "ask", "old", "new", "theirs"])
        self.assertEqual([line.text.split()[1] for line in lines if line.pr], ["held", "held", "check", "merge", "respond", "respond", "review", "review", "review"])

    def test_delivery_needs_you_goes_the_same_way(self):
        rows = [line.run.key for line in deliveries([run("1", "finished", pr="u"), run("2", "wait"), run("3", "stop")], [], lambda r: "", WIDE) if line.run]
        self.assertEqual(rows, ["3", "2", "1"])

    def test_the_pile_counts_what_needs_you_once(self):
        runs = [run("pr-7", "finished", pr="u", reviewing=True), run("9", "stop"), run("8")]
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
        lines = pulls({"prs": {"error": "", "items": [pr(move="others")]}}, WIDE, lambda p: run("pr-7", "finished", pr="u", reviewing=True))
        self.assertIn("Needs you 1", joined(lines))
        self.assertIn("check", next(line for line in lines if line.pr).text)

    def test_a_posted_review_goes_by_whose_move_it_is(self):
        posted = run("pr-7", "finished", pr="u", reviewing=True, reviewed="abc", posted="abc")
        self.assertIn("With people 1", joined(pulls({"prs": {"error": "", "items": [pr(move="others", state="waiting for fixes")]}}, WIDE, lambda p: posted)))
        self.assertIn("waiting", next(line for line in pulls({"prs": {"error": "", "items": [pr(move="others", state="waiting for fixes")]}}, WIDE, lambda p: posted) if line.pr).text)

    def test_the_next_move_on_your_unreviewed_green_pr_is_to_merge_it(self):
        said = next_move(pr(move="you", state="ready to merge") | {"mine": True}, None, "")
        self.assertEqual(said, "Nobody has to review it, so it's ready to merge.")

    def test_the_detail_leads_with_the_next_move_then_the_briefing(self):
        done = run("pr-7", "finished", pr="u", reviewing=True)
        text = joined(pull(pr(), WIDE, pull_story(pr(), done, "AI: approve, 1 note(s)", "Intent: tidy up", "", [], WIDE)))
        self.assertLess(text.index("AI: approve, 1 note(s). g opens it in hunk"), text.index("Intent: tidy up"))
        self.assertLess(text.index("Intent: tidy up"), text.index("Reviews"))

    def test_a_run_of_one_stage_shows_the_whole_journey(self):
        steps = [{"id": name, "stage": name.title(), "kind": "agent"} for name in ("requirements", "design", "queue")]
        talk = run("prep-7", "finished", landed="designed", step=2, until=2)
        talk.pipeline = {"name": "prepare", "steps": steps}
        files = ("/x/work-item.md", "/x/requirements.md", "/x/design.md")
        lines = [line.text for line in timeline(talk, [], files, WIDE)]
        text = "\n".join(lines)
        self.assertLess(text.index("Requirements"), text.index("requirements.md"))
        self.assertLess(text.index("Design"), text.index("design.md"))
        self.assertIn("not started", next(line for line in lines if "Queue" in line))
        self.assertIn("●", next(line for line in lines if "requirements.md" in line))
        self.assertIn("○", next(line for line in lines if "queue" in line and "Queue" not in line))

    def test_a_sweep_says_what_it_left_alone_on_its_row_and_detail(self):
        left = "Close 116, Say goodbye: it has a run, held."
        found = run("sweep-docs-1", "finished", sweeping="docs", landed="swept", left_alone=[left])
        row = run_item(found, "docs sweep", "")
        self.assertEqual((row.title, row.tone), ("docs sweep, left 1 alone", "yellow"))
        self.assertIn(f"Left alone: {left}", joined(drill(found, [], "docs sweep", "", "", WIDE)))

    def test_a_sweep_that_left_nothing_alone_looks_as_before(self):
        found = run("sweep-docs-1", "finished", sweeping="docs", landed="swept")
        row = run_item(found, "docs sweep", "")
        self.assertEqual((row.title, row.tone), ("docs sweep", ""))
        self.assertNotIn("Left alone", joined(drill(found, [], "docs sweep", "", "", WIDE)))

    def test_a_review_starts_from_its_pr_and_a_sweep_from_the_backlog(self):
        steps = [{"id": "look", "kind": "agent"}]
        for fields, word in (({"reviewing": True}, "PR"), ({"sweeping": "docs"}, "backlog"), ({}, "work item")):
            found = run("x", "finished", **fields)
            found.pipeline = {"name": "x", "steps": steps}
            [row] = [line.text for line in timeline(found, [], ("/x/work-item.md",), WIDE) if "work-item.md" in line.text]
            self.assertTrue(row.lstrip("└├│● ─").startswith(word), row)

    def test_a_staged_timeline_with_no_stage_of_its_own_heads_the_work_item(self):
        found = run("x", "finished")
        found.pipeline = {"name": "x", "steps": [{"id": "look", "kind": "agent", "stage": "Plan"}]}
        self.assertTrue(any(line.text.startswith(" Work item   done") for line in timeline(found, [], ("/x/work-item.md",), WIDE)))

    def test_every_file_with_the_work_item_says_what_it_is(self):
        draft = run("7", "finished")
        draft.pipeline = {"name": "x", "steps": [{"id": "look", "kind": "agent"}]}
        rows = [line.text for line in timeline(draft, [], ("/x/work-item.md", "/x/answers.md"), WIDE) if ".md" in line.text]
        self.assertIn("work item", rows[0])
        self.assertIn("your answers", rows[1])

    def test_queued_work_items_show_first_to_go_at_the_top(self):
        items = [{"key": key, "title": key, "column": "queued"} for key in ("1", "2")]
        lines = backlog({"repos": {"r": {"error": "", "items": items}}}, {}, lambda repo, key: False, 60, lambda repo, key: -int(key))
        rows = [line.text for line in lines if "r/" in line.text]
        self.assertIn("r/2", rows[0])

    def test_usage_keeps_totals_and_has_no_hourly_table(self):
        now = datetime(2026, 11, 2, 10, 30).timestamp()
        text = joined(usage_view([{"at": now - 60, "cpu": 1.0, "ram": 1.0, "five": 1, "agents": 1}], [], None, now))
        self.assertIn("Totals", text)
        self.assertNotIn("Each of the last 24 hours", text)

    def test_draft_replies_sit_under_the_step_that_wrote_them(self):
        steps = [{"id": "reply", "stage": "Review", "kind": "agent", "prompt": "reply-pr.md", "output": "reply.md"}]
        draft = run("reply-7", "finished")
        draft.pipeline = {"name": "reply", "steps": steps}
        lines = [line.text for line in timeline(draft, [], ("/x/reply.md", "/x/replies.json", "/x/work-item.md"), WIDE)]
        self.assertLess(next(i for i, text in enumerate(lines) if "reply.md" in text), next(i for i, text in enumerate(lines) if "replies.json" in text))
        self.assertIn("draft replies", next(text for text in lines if "replies.json" in text))

    def test_a_rounds_files_stay_together_under_its_step(self):
        draft = run("reply-7", "finished")
        draft.pipeline = {"name": "reply", "steps": [{"id": "reply", "stage": "Review", "kind": "agent", "prompt": "reply-pr.md", "output": "reply.md"}]}
        files = ("/x/work-item.md", "/x/reply.md", "/x/replies.json", "/x/reply-1.md", "/x/replies-1.json")
        shut = [line.text for line in timeline(draft, [], files, WIDE)]
        self.assertIn("+1 older", joined(timeline(draft, [], files, WIDE)))
        self.assertFalse([text for text in shut if "-1." in text])
        lines = [line.text for line in timeline(draft, [], files, WIDE, earlier=True)]
        order = [next(i for i, text in enumerate(lines) if name in text) for name in ("work-item.md", "reply.md", "replies.json", "reply-1.md", "replies-1.json")]
        self.assertEqual(order, sorted(order))
        self.assertIn("round 1", next(text for text in lines if "reply-1.md" in text))
        self.assertIn("draft replies", next(text for text in lines if "replies-1.json" in text))

    def test_set_aside_files_stay_with_their_step_as_older_rounds(self):
        draft = run("7", "finished")
        draft.pipeline = {"name": "x", "steps": [{"id": "pr-text", "kind": "agent"}, {"id": "open-pr", "kind": "command"}]}
        self.assertEqual(home_step("/x/stale-1.pr.md", draft, []), 0)
        files = ("/x/work-item.md", "/x/stale-1.pr.md", "/x/stale-1.rework-plan.md")
        shut = [line.text for line in timeline(draft, [], files, WIDE)]
        self.assertFalse([text for text in shut if "stale-" in text])
        opened = [line.text for line in timeline(draft, [], files, WIDE, earlier=True)]
        row = next(text for text in opened if "stale-1.rework-plan.md" in text)
        self.assertIn(FILE_NOTES["rework-plan.md"], row)
        self.assertGreater(opened.index(row), next(i for i, text in enumerate(opened) if "open-pr" in text))

    def test_a_step_of_your_own_after_the_review_leaves_its_notes_with_it(self):
        done = run("7", "finished")
        done.pipeline = {"name": "x", "steps": [{"id": "ai-review", "kind": "agent", "prompt": "ai-review.md"}, {"id": "security", "kind": "agent", "prompt": "security.md"}]}
        lines = [line.text for line in timeline(done, [], ("/x/ai-review.md", "/x/notes.json", "/x/security.md"), WIDE)]
        self.assertLess(next(i for i, text in enumerate(lines) if "notes.json" in text), next(i for i, text in enumerate(lines) if "security.md" in text))

    def delivered(self, *names, staged=True):
        done = run("7", "finished")
        steps = [{"id": step, "kind": "agent"} for step in ("tasks", "build", "proof", "pr-text", "open-pr", "ci", "security", "restack", "copilot")]
        done.pipeline = {"name": "ticket", "steps": steps, **({"work_item_stage": "Plan and Design"} if staged else {})}
        done.step = len(steps)
        return [line.text for line in timeline(done, [], tuple(f"/x/{name}" for name in ("work-item.md", *names)), WIDE, earlier=True)]

    def test_files_written_while_delivering_stay_out_of_the_work_item_group(self):
        for staged in (True, False):
            lines = self.delivered("feedback.md", "stale-1.review.md", "lead.json", "evidence.md", "tasks.md", "build.md", staged=staged)
            work_item = lines[:next(i for i, text in enumerate(lines) if "● tasks" in text)]
            self.assertEqual([text for text in work_item if ".md" in text or ".json" in text and "brief" not in text], [text for text in work_item if "work-item.md" in text])
            self.assertTrue(any("evidence.md" in text for text in lines))

    def test_the_write_time_picks_the_step(self):
        ran = run("7", "finished")
        ran.pipeline = {"name": "ticket", "steps": [{"id": step, "kind": "agent"} for step in ("tasks", "build", "ci")]}
        ran.step = 2
        events = [event("step", step=step, state="running", at=f"2026-10-31T12:3{n}:00Z") for n, step in enumerate(("tasks", "build", "ci"))]
        start = datetime(2026, 10, 31, 12, 30, tzinfo=UTC).timestamp()
        with tempfile.TemporaryDirectory() as folder:
            for name, after, step in (("findings.json", 30, 0), ("findings.json", 90, 1), ("departures.md", 30, 1), ("disputed.md", 90, 2), ("standards.md", 30, 1), ("rubric.md", 60.5, 1), ("rounds.json", 30, 1), ("held-ci.md", 500, 2)):
                path = Path(folder) / name
                path.write_text("x")
                os.utime(path, (start + after, start + after))
                self.assertEqual(step, home_step(str(path), ran, events), name)

    def test_a_file_nothing_can_place_goes_under_other_last(self):
        lines = self.delivered("invented.md")
        self.assertIn("Other", lines[-2])
        self.assertIn("invented.md", lines[-1])
        self.assertNotIn("Other", " ".join(lines[:-2]))

    def test_every_known_run_file_has_a_home(self):
        known = {*FILE_NOTES, MERGES, MERGE_HEADS, *YOUR_REVIEW_FILES, *(name for names in SIDE_FILES.values() for name in names)} - {"work-item.md", "answers.md", "context.md"}
        lines = self.delivered(*sorted(known))
        self.assertNotIn("Other", " ".join(lines))
        work_item = lines[:next(i for i, text in enumerate(lines) if "● tasks" in text)]
        self.assertFalse([name for name in known if any(name in text for text in work_item)])

    def test_replies_show_before_they_go(self):
        draft = run("reply-7", "finished", pr="u", replying=True)
        story = joined(pull_story(pr(mine=True, state="changes requested"), draft, "", "", "", [], WIDE, [{"comment": 3, "about": "total.py:3", "reply": "Now adds b.", "fixed": True}, {"comment": None, "reply": "> Why?\nBecause."}]))
        self.assertIn("Replies to post", story)
        self.assertIn("On total.py:3, with the commit", story)
        self.assertIn("On the PR", story)
        self.assertIn("tell it what to change", story)

    def test_fixed_says_who_is_holding_it_and_what_a_does(self):
        sent = run("reply-7", "finished", pr="u", replying=True, replied=True)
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
        self.assertEqual(self.marks(stands="finished", step=4), [("●", "green")] * 3)

    def test_a_stopped_stage_is_red(self):
        self.assertEqual(self.marks(stands="stop", step=2), [("●", "green"), ("◐", "red"), ("○", "dim")])

    def test_waiting_on_a_person_is_amber(self):
        self.assertEqual(self.marks(stands="wait", step=0)[0], ("◐", "yellow"))

    def test_a_stage_that_went_round_again_stays_amber(self):
        self.assertEqual(self.marks(stands="finished", step=4, loops={"c": 1}), [("●", "green"), ("●", "yellow"), ("●", "green")])

    def test_each_stage_has_a_word(self):
        staged = run(stands="finished", step=4, loops={"c": 1})
        staged.pipeline = {"name": "x", "steps": self.STEPS}
        self.assertEqual([stage_state(staged, g)[2] for g in stage_groups(self.STEPS)], ["done", "done after rework", "done"])

    def test_attempt_counters_arent_rework(self):
        self.assertEqual(self.marks(stands="finished", step=4, loops={"c#": 2})[1], ("●", "green"))

    def test_a_dropped_stage_is_red(self):
        self.assertEqual(self.marks(stands="finished", landed="dropped", step=2)[1], ("◐", "red"))

class Errors(unittest.TestCase):
    def test_only_the_first_line_of_a_tools_error_shows(self):
        self.assertEqual(first_line("gh api failed: run gh auth login\nAlternatively, set GH_TOKEN"), "gh api failed: run gh auth login")

class Statuses(unittest.TestCase):
    def test_waiting_on_people_and_finished_work_dont_look_like_buttons(self):
        self.assertEqual(run_style(run(stands="finished")), "on-others")
        self.assertEqual(run_style(run(stands="finished", landed="dropped")), "dim")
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

class OpenLead(unittest.TestCase):
    SPACES = {"result": {"workspaces": [{"workspace_id": "w2", "label": "workshop"}]}}

    def test_goes_back_to_an_open_lead_tab(self):
        tabs = {"result": {"tabs": [{"tab_id": "w2:t1", "label": "Dashboard"}, {"tab_id": "w2:t2", "label": "Principal"}]}}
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
        self.assertEqual(kept["permissions"]["additionalDirectories"], [str(lead.parent), f"{home}/.config/workshop", f"{home}/.herdr/worktrees", f"{home}/.local/state/lead-handover"])
        asked.assert_called_with("herdr", "tab", "create", "--workspace", "w2", "--cwd", str(lead), "--label", "Principal", "--focus")
        self.assertEqual(called.call_args.args[:4], ("herdr", "pane", "run", "w2:p5"))
        self.assertEqual((typed[:2], typed[3:]), (["claude", "--settings"], ["--name", "Principal", "--continue"]))
        self.assertIn("Bash(git push --force*)", flag["permissions"]["deny"])

    def test_the_tab_tags_its_telemetry_as_lead_after_your_own_tags(self):
        tabs = {"result": {"tabs": []}}
        made = {"result": {"root_pane": {"pane_id": "w2:p5"}}}
        with tempfile.TemporaryDirectory() as folder:
            lead = Path(folder) / "lead"
            with mock.patch.object(Tools, "open_board"), mock.patch("workshop.tools.run_json", side_effect=[self.SPACES, tabs, made]), mock.patch("workshop.tools.run"), mock.patch("workshop.tools.Path.home", return_value=Path(folder)), mock.patch("workshop.tools.claude_settings", return_value={"env": {"OTEL_RESOURCE_ATTRIBUTES": "host=dev"}}):
                Tools().open_lead(lead)
            kept = json.loads((lead / ".claude" / "settings.local.json").read_text())
        self.assertEqual(kept["env"]["OTEL_RESOURCE_ATTRIBUTES"], "host=dev,role=principal")
        self.assertEqual(kept["hooks"]["PostToolUse"][0]["hooks"][0]["command"], "workshop hide-tokens")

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
            self.assertEqual(list(json.loads(text).get("env", {})), ["OTEL_RESOURCE_ATTRIBUTES"])
            self.assertNotIn("agent-token-for-tests", text)

    def test_a_first_talk_starts_fresh(self):
        tabs = {"result": {"tabs": []}}
        made = {"result": {"root_pane": {"pane_id": "w2:p5"}}}
        with tempfile.TemporaryDirectory() as folder:
            with mock.patch.object(Tools, "open_board"), mock.patch("workshop.tools.run_json", side_effect=[self.SPACES, tabs, made]), mock.patch("workshop.tools.run") as called, mock.patch("workshop.tools.Path.home", return_value=Path(folder)):
                Tools().open_lead(Path(folder) / "lead")
        self.assertNotIn("--continue", called.call_args.args[4])
        self.assertEqual(shlex.split(called.call_args.args[4])[3:], ["--name", "Principal"])

    def test_the_session_takes_the_name_you_give_and_the_tab_stays_lead(self):
        tabs = {"result": {"tabs": []}}
        made = {"result": {"root_pane": {"pane_id": "w2:p5"}}}
        with tempfile.TemporaryDirectory() as folder:
            lead = Path(folder) / "lead"
            with mock.patch.object(Tools, "open_board"), mock.patch("workshop.tools.run_json", side_effect=[self.SPACES, tabs, made]) as asked, mock.patch("workshop.tools.run") as called, mock.patch("workshop.tools.Path.home", return_value=Path(folder)):
                Tools().open_lead(lead, name="Team lead; it's me")
        self.assertEqual(shlex.split(called.call_args.args[4])[3:], ["--name", "Team lead; it's me"])
        asked.assert_called_with("herdr", "tab", "create", "--workspace", "w2", "--cwd", str(lead), "--label", "Principal", "--focus")

class OpenBoard(unittest.TestCase):
    def test_asks_herdr_to_move_it_first_and_a_failure_is_harmless(self):
        with mock.patch("workshop.tools.socket.socket") as made:
            Tools()._to_top("w3")
            sent = json.loads(made.return_value.__enter__.return_value.sendall.call_args.args[0])
            self.assertEqual((sent["method"], sent["params"]), ("workspace.move", {"workspace_id": "w3", "insert_index": 0}))
            made.return_value.__enter__.return_value.connect.side_effect = OSError("no server")
            Tools()._to_top("w3")

    BOARD_SPACES = {"result": {"workspaces": [{"workspace_id": "w1", "label": "repo"}, {"workspace_id": "w2", "label": "workshop"}]}}
    BOARD_TABS = {"result": {"tabs": [{"tab_id": "w2:t1", "label": "Dashboard"}, {"tab_id": "w2:t2", "label": "Principal"}]}}
    BOARD_PANES = {"result": {"panes": [{"pane_id": "w2:p1", "tab_id": "w2:t1"}, {"pane_id": "w2:p2", "tab_id": "w2:t2"}]}}

    @staticmethod
    def running(*argv):
        return {"result": {"process_info": {"foreground_processes": [{"argv": list(argv)}]}}}

    def test_goes_back_to_an_open_board(self):
        answers = [self.BOARD_SPACES, self.BOARD_TABS, self.BOARD_PANES, self.running("/usr/bin/python3", "/home/me/.local/bin/workshop", "board")]
        with mock.patch("workshop.tools.run_json", side_effect=answers), mock.patch("workshop.tools.run") as called:
            Tools().open_board()
        called.assert_called_once_with("herdr", "workspace", "focus", "w2")

    def test_starts_the_board_again_in_a_bare_shell(self):
        answers = [self.BOARD_SPACES, self.BOARD_TABS, self.BOARD_PANES, self.running("/usr/bin/zsh")]
        with mock.patch("workshop.tools.run_json", side_effect=answers), mock.patch("workshop.tools.run") as called:
            Tools().open_board()
        called.assert_any_call("herdr", "tab", "focus", "w2:t1")
        ran = next(c.args for c in called.call_args_list if c.args[:3] == ("herdr", "pane", "run"))
        self.assertEqual(ran[3], "w2:p1")
        self.assertTrue(ran[4].startswith("exec ") and ran[4].endswith("workshop board"))
        self.assertEqual(called.call_args.args, ("herdr", "workspace", "focus", "w2"))

    def test_makes_a_dashboard_tab_when_it_is_gone(self):
        tabs = {"result": {"tabs": [{"tab_id": "w2:t2", "label": "Principal"}]}}
        made = {"result": {"root_pane": {"pane_id": "w2:p3"}}}
        with mock.patch("workshop.tools.run_json", side_effect=[self.BOARD_SPACES, tabs, made]) as asked, mock.patch("workshop.tools.run") as called:
            Tools().open_board()
        self.assertEqual(asked.call_args.args[:4], ("herdr", "tab", "create", "--workspace"))
        self.assertIn("Dashboard", asked.call_args.args)
        ran = next(c.args for c in called.call_args_list if c.args[:3] == ("herdr", "pane", "run"))
        self.assertEqual(ran[3], "w2:p3")

    def test_opens_one_when_there_is_none(self):
        answers = [{"result": {"workspaces": []}}, {"result": {"workspace": {"workspace_id": "w3"}, "tab": {"tab_id": "w3:t1"}, "root_pane": {"pane_id": "w3:p1"}}}]
        with mock.patch("workshop.tools.run_json", side_effect=answers), mock.patch("workshop.tools.run") as called, mock.patch.object(Tools, "_to_top") as top:
            Tools().open_board()
        top.assert_called_once_with("w3")
        called.assert_any_call("herdr", "tab", "rename", "w3:t1", "Dashboard")
        self.assertEqual(called.call_args.args[:3], ("herdr", "pane", "run"))
        self.assertTrue(called.call_args.args[4].startswith("exec ") and called.call_args.args[4].endswith("workshop board"))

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

if __name__ == "__main__":
    unittest.main()
