import isolation  # noqa: F401
import sys
import unittest
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.events import logged_as
from workshop.stats import stats, stats_data  # noqa: E402


def spent(key, step, usd=0.5, repo="a"):
    return {"type": "spent", "repo": repo, "key": key, "step": step, "turns": 2, "tokens_in": 100, "tokens_out": 10, "minutes": 1.0, "usd": usd}


def done(key):
    return {"type": "finished", "repo": "a", "key": key}


def back(key, by, verdict):
    return {"type": "sent_to", "repo": "a", "key": key, "step": "build", "sender": by, "verdict": verdict}


def rejected(key):
    return {"type": "rejected", "repo": "a", "key": key, "note": "No"}


# 1 is clean and prepared first, 2 to 5 the machine sent back, 6 you rejected twice, and you reworked 7.
LOG = [
    spent("prep-1", "design", usd=1.0),
    spent("1", "build"),
    done("1"),
    *(e for key, by, verdict in (("2", "ai-review", "CHANGES_NEEDED"), ("3", "qa", "FAILED"), ("4", "ci", "FAILED"), ("5", "copilot", "COMMENTS")) for e in (spent(key, "build"), back(key, by, verdict), spent(key, "build"), done(key))),
    spent("6", "build"),
    rejected("6"),
    back("6", "approve", "REJECTED"),
    rejected("6"),
    back("6", "ci", "REJECTED"),
    spent("6", "build"),
    done("6"),
    spent("7", "build"),
    done("7"),
    {"type": "rework", "repo": "a", "key": "7"},
]


def at(kind, key, day, hour, minute=0, **fields):
    """An event at a local time in November 2026, where the 9th is a Monday, stamped as the log stamps it."""
    stamp = datetime(2026, 11, day, hour, minute).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"at": stamp, **logged_as(kind), "repo": "a", "key": key, **fields}


def acted(key, day, hour, minute=0, what="approve", step="tasks-ok"):
    return at("intervened", key, day, hour, minute, what=what, step=step)


DATA = {"tickets_finished", "first_pass", "first_pass_machine", "cost_per_ticket", "rounds_per_ticket", "analysis", "sent_back", "send_back_causes", "send_backs_per_merged", "interventions", "retried_by_rule", "stops", "by_step", "by_model", "by_repo", "by_ticket", "merged_without_approval", "watch_calls", "findings", "corrections", "scores", "risk_review", "board", "free_slots", "denied", "clashes", "soft_limit_by_step", "test_minutes_by_step", "design_note", "security_rounds", "lead_cost_per_merged", "ladder_rungs", "finding_causes", "overlaps", "hidden_checks"}
ROWS = {"rounds", "tokens_in", "tokens_out", "minutes", "usd", "unpriced"}


class SecurityRounds(unittest.TestCase):
    def test_the_rounds_security_alone_caused_are_counted_before_and_after(self):
        def ended(key, **fields):
            return {"repo": "a", "key": key, "type": "step", "step": "security", "state": "done", **fields}

        def claim(key):
            return {"repo": "a", "key": key, "type": "claimed"}

        log = [claim("1"), ended("1"), back("1", "security", "CHANGES_NEEDED"), ended("1"), claim("1"), ended("1", together=True), back("1", "ai-review", "CHANGES_NEEDED"), claim("2"), ended("2", together=True), back("2", "security", "CHANGES_NEEDED"), spent("1", "security")]
        self.assertEqual(stats_data(log)["security_rounds"], {"before": {"runs": 1, "rounds": 1, "per_run": 1.0}, "after": {"runs": 2, "rounds": 1, "per_run": 0.5}})
        self.assertIn("  after: 0.50 (1 over 2 runs)", stats(log))
        self.assertEqual(stats_data([])["security_rounds"]["after"], {"runs": 0, "rounds": 0, "per_run": None})


class Corrections(unittest.TestCase):
    def test_open_proposals_are_listed_by_repo_and_the_rest_counted(self):
        events = [at("correction", "sweep-learn-1", 9, 10, correction=key, state=state, **fields) for key, state, fields in (("stop:ci", "proposed", {}), ("qa:a.py", "approved", {"work_item": "42"}), ("qa:b.py", "approved", {"work_item": "43"}), ("qa:c.py", "rejected", {}), ("qa:d.py", "approved", {"work_item": "44"}))]
        events.append(at("landed", "43", 10, 10, state="merged"))
        events.append(at("dropped", "44", 10, 11, reason="Not now"))
        self.assertEqual(stats_data(events)["corrections"], {"a": {"open": {"qa:a.py": "approved as 42, not landed", "stop:ci": "waiting for you"}, "landed": 1, "rejected": 1, "released": 1}})
        self.assertIn("Corrections:\n  a: 1 landed, 1 rejected, 1 released\n    qa:a.py: approved as 42, not landed\n    stop:ci: waiting for you", stats([*events, spent("1", "build")]))


class WatchCalls(unittest.TestCase):
    def test_each_repos_totals_give_calls_per_tick(self):
        events = [{"type": "watch_read", "repo": "a", "key": "watch", "ticks": ticks, "calls": calls, "fell_back": fell} for ticks, calls, fell in ((12, 12, 0), (8, 18, 1))]
        self.assertEqual(stats_data(events)["watch_calls"], {"a": {"ticks": 20, "calls": 30, "per_tick": 1.5, "fell_back": 1}})
        self.assertIn("PR watch, GitHub calls per tick:\n  a: 20 ticks, 1.5 calls per tick, 1 fell back to single reads", stats([*LOG, *events]))
        self.assertNotIn("PR watch", stats(LOG))


def found(kind, outcome, model="opus", month=11):
    return {"at": f"2026-{month}-02T10:00:00Z", "type": "finding", "repo": "a", "key": "1", "step": "ai-review", "id": "F1", "kind": kind, "outcome": outcome, "round": 1, "model": model}


class Findings(unittest.TestCase):
    LOG = [*LOG, found("blocking", "fixed"), found("blocking", "disputed"), found("blocking", "dropped", "", 12), found("note", "accepted", month=12)]

    def test_outcomes_are_grouped_by_kind_model_and_month(self):
        data, text = stats_data(self.LOG)["findings"], stats(self.LOG)
        self.assertEqual(data["by_kind"]["blocking"], {"total": 3, "fixed": 1, "dropped": 1, "disputed": 1, "accepted": 0, "open": 0, "fixed_share": 0.3333, "noise_share": 0.6667})
        self.assertEqual((list(data["by_model"]), list(data["by_month"])), (["not recorded", "opus"], ["2026-11", "2026-12"]))
        self.assertIn("Findings by kind:\n  blocking: 3 findings, 1 fixed, 1 dropped, 1 disputed, 0 accepted, 0 open; 33% fixed, 67% disputed or dropped", text)
        self.assertIn("Findings by model:", text)
        self.assertIn("  2026-12: 2 findings", text)

    def test_a_log_with_none_shows_nothing(self):
        self.assertEqual(stats_data(LOG)["findings"], {"by_kind": {}, "by_model": {}, "by_month": {}})
        self.assertNotIn("Findings by", stats(LOG))


class Data(unittest.TestCase):
    def test_nothing_recorded_has_the_same_keys_with_zeros(self):
        found = stats_data([])
        self.assertEqual(set(found), DATA)
        self.assertEqual((found["tickets_finished"], found["cost_per_ticket"], found["rounds_per_ticket"]), (0, None, None))
        self.assertEqual((found["sent_back"], found["by_step"], found["stops"]), ({}, {}, {}))
        self.assertEqual(found["interventions"], {"count": 0, "per_ticket": 0, "where": {}, "median_wait_minutes": None, "stops_measured": 0})
        self.assertEqual((found["board"]["answers"], found["board"]["sessions"], found["board"]["median_seconds_to_answer"]), (0, 0, None))

    def test_the_figures_agree_with_the_text(self):
        found, text = stats_data(LOG), stats(LOG)
        self.assertEqual(set(found), DATA)
        self.assertIn(f"First pass: {found['first_pass']} of {found['tickets_finished']}", text)
        self.assertIn(f"First pass by the machine: {found['first_pass_machine']} of {found['tickets_finished']}", text)
        self.assertEqual(set(found["cost_per_ticket"]), {"total", "delivery", "prepare"})
        self.assertIn(f"${found['cost_per_ticket']['total']:.2f} ", text)
        self.assertIn(f"Rounds per work item: {found['rounds_per_ticket']:.2f}", text)
        for who, n in found["sent_back"].items():
            self.assertIn(f"  {who}: {n}", text)
        self.assertEqual(found["sent_back"]["you"], 3)
        build = found["by_step"]["build"]
        self.assertEqual(set(build), ROWS)
        self.assertIn(f"build: {build['rounds']} rounds, {build['tokens_in']:,} tokens in", text)
        self.assertEqual(set(found["by_ticket"]["a/1"]), ROWS)

    def test_an_unpriced_round_is_flagged_not_counted_as_nothing(self):
        found = stats_data([spent("1", "build", usd=None), spent("1", "build")])
        self.assertEqual((found["by_step"]["build"]["usd"], found["by_step"]["build"]["unpriced"]), (0.5, True))

    def test_stops_and_interventions_are_counted(self):
        log = [at("stop", "1", 1, 9, reason="CI hasn't finished"), acted("1", 1, 10), at("rule_retried", "1", 1, 11, rule="lint")]
        found = stats_data(log)
        self.assertEqual(found["stops"], {"CI": 1})
        self.assertEqual(found["retried_by_rule"], {"lint": 1})
        self.assertEqual(set(found["interventions"]), {"count", "per_ticket", "where", "median_wait_minutes", "stops_measured"})
        self.assertEqual((found["interventions"]["count"], found["interventions"]["stops_measured"]), (1, 1))


class Interventions(unittest.TestCase):
    def test_per_work_item_and_where_with_the_top_five(self):
        kinds = [("approve", "tasks-ok")] * 6 + [("answer", "build")] * 5 + [("retry", "qa")] * 4 + [("your-review", "")] * 3 + [("talk", "ci")] * 2 + [("drop", "qa")]
        events = [spent("1", "build"), *(acted("1", 9, 10, what=what, step=step) for what, step in kinds), spent("prep-1", "design"), spent("2", "build")]
        text = stats(events)
        self.assertIn("Interventions per work item: 10.50 (21 in all)", text)
        self.assertIn("Where you stepped in:\n  6 x approve at tasks-ok\n  5 x answer at build\n  4 x retry at qa\n  3 x your-review\n  2 x talk at ci\nBy step:", text)

    def test_work_items_over_before_recording_began_dont_dilute_it(self):
        old = [spent(f"old-{n}", "build") for n in range(60)]
        new = [e for n in range(10) for e in (spent(str(n), "build"), *(acted(str(n), 9, 10) for _ in range(3)))]
        self.assertIn("Interventions per work item: 3.00 (30 in all)", stats([*old, *new]))

    def test_a_work_item_under_way_counts_if_you_only_acted_on_it(self):
        events = [spent("1", "build"), spent("2", "build"), acted("1", 9, 10), acted("2", 9, 11), spent("3", "build")]
        self.assertIn("Interventions per work item: 0.67 (2 in all)", stats(events))

    def test_a_look_for_standing_decisions_is_no_work_item(self):
        events = [spent("1", "build"), acted("1", 9, 10), back("1", "ai-review", "CHANGES_NEEDED"), spent("lead", "operator", repo="workshop")]
        text = stats(events)
        self.assertIn("Interventions per work item: 1.00 (1 in all)", text)
        self.assertIn("ai-review: 1 (1.00 per work item)", text)

    def test_the_median_wait_is_in_working_time(self):
        events = [
            spent("1", "build"),
            at("stop", "1", 9, 10, reason="x"),
            acted("1", 9, 10, 20),
            acted("1", 9, 15),  # the same stop, so it counts once
            at("wait", "2", 6, 17, 30, reason="x"),
            acted("2", 9, 8, 10),  # 40 working minutes over a weekend
            at("finished", "3", 7, 10),
            acted("3", 7, 12),  # a Saturday
            at("stop", "4", 9, 9, reason="x"),
            at("lead_retried", "4", 9, 9, 5),
            acted("4", 9, 16),
            at("finished", "5", 9, 9),
            at("landed", "5", 9, 10),
            acted("5", 9, 16),
        ]
        self.assertIn("Median wait on you: 20 min of working time, over 3 stops, 1 of them wholly out of hours", stats(events))

    def test_your_hours_set_the_clock(self):
        events = [spent("1", "build"), at("stop", "1", 7, 10, reason="x"), acted("1", 7, 12)]
        self.assertIn("120 min of working time, over 1 stops, 0 of them", stats(events, {"sat": (8, 18)}))

    def test_a_log_from_before_shows_none_of_it(self):
        text = stats([spent("1", "build"), at("stop", "1", 9, 10, reason="x"), done("1")])
        for line in ("Interventions", "stepped in", "wait on you"):
            self.assertNotIn(line, text)


class RetriedByRule(unittest.TestCase):
    def test_they_are_counted_by_rule_with_no_intervention_to_stand_beside(self):
        events = [spent("1", "qa"), *(at("rule_retried", key, 2, 9, rule=rule) for key, rule in (("1", "agent gone"), ("2", "CI pending"), ("3", "agent gone")))]
        self.assertIn("Retried by rule, before reaching you: 3\n  2 x agent gone\n  1 x CI pending", stats(events))

    def test_a_log_with_none_says_nothing(self):
        self.assertNotIn("Retried by rule", stats([spent("1", "qa")]))


class SkippedReviews(unittest.TestCase):
    def test_they_are_counted_by_step(self):
        events = [spent("1", "qa"), *(at("review_skipped", key, 2, 9, step=step, head="h") for key, step in (("1", "ai-review"), ("2", "security"), ("3", "ai-review")))]
        self.assertIn("Reviews skipped, nothing changed since they passed: 3\n  2 x ai-review\n  1 x security", stats(events))

    def test_a_log_with_none_says_nothing(self):
        self.assertNotIn("Reviews skipped", stats([spent("1", "qa")]))


def shadow(key, verdict="passes", step="handover", source="ticket", head="h"):
    return {"type": "shadow", "repo": "a", "key": key, "step": step, "verdict": verdict, "source": source, "why": [], **({"head": head} if step == "handover" else {})}


def then(kind, key, **fields):
    return {"at": "2026-11-09T10:00:00Z", **logged_as(kind), "repo": "a", "key": key, **fields}


def merged(key, head="h"):
    return then("merged", key, head=head)


def did(key, what, step=""):
    return then("intervened", key, what=what, step=step)


class ShadowVerdicts(unittest.TestCase):
    LOG = [
        spent("1", "build"),
        shadow("1"), did("1", "your-review"), merged("1"),  # passed, unchanged
        shadow("2"), merged("2", "other"),  # passed, a moved branch
        shadow("3", "asks"), merged("3"),  # asked, unchanged
        shadow("4", "asks", source="docs"), then("rework", "4"), shadow("4", source="docs"), merged("4"),  # asked, reworked
        shadow("5"), then("landed", "5", state="closed"),
        shadow("6"), then("dropped", "6", reason=""),
        shadow("7"),  # still open
        shadow("8"), then("restacked", "8", onto="main"), merged("8", "other"),
        shadow("9"), then("merged", "9"),  # no head to compare
        shadow("10", step="approve", source="docs"), did("10", "approve", "approve"),
        shadow("11", step="approve"), did("11", "reject", "approve"), shadow("11", step="approve"), did("11", "approve", "approve"),
        shadow("12", source="logs"), merged("12"), then("dropped", "12", reason=""),  # dropped after its merge
    ]

    def test_false_approvals_come_first_each_run_named(self):
        text = stats(self.LOG)
        self.assertIn("Shadow false approvals, passed and then changed by you:\n  a/2 at handover (ticket)\n  a/5 at handover (ticket)\n  a/6 at handover (ticket)\n  a/11 at approve (ticket)\nShadow verdict", text)

    def test_each_source_counts_its_handovers_and_gates_apart(self):
        text = stats(self.LOG)
        self.assertIn("Shadow verdict on handovers, by source:\n  docs: 1 judged, 1 matched, 0 false approvals, 0 missed savings\n  logs: 1 judged, 1 matched, 0 false approvals, 0 missed savings\n  ticket: 5 judged, 1 matched, 3 false approvals, 1 missed savings\n", text)
        self.assertIn("Shadow verdict on gates, by source:\n  docs: 1 judged, 1 matched, 0 false approvals, 0 missed savings\n  ticket: 1 judged, 0 matched, 1 false approvals, 0 missed savings", text)
        self.assertIn("Shadow handovers left out, as a restack moved the head: 1", text)

    def test_interventions_a_passing_verdict_would_have_saved(self):
        self.assertIn("Interventions an automatic approval would have saved: 3\n  2 x approve at approve\n  1 x your-review", stats(self.LOG))

    def test_an_asking_verdict_saves_nothing(self):
        events = [spent("1", "build"), shadow("1", "asks", "approve"), did("1", "approve", "approve"), shadow("1", "asks"), did("1", "your-review")]
        self.assertNotIn("would have saved", stats(events))

    def test_a_restart_is_judged_as_its_own_attempt(self):
        events = [spent("1", "build"), then("claimed", "1"), shadow("1"), then("dropped", "1"), then("claimed", "1"), shadow("1"), merged("1")]
        self.assertIn("ticket: 2 judged, 1 matched, 1 false approvals", stats(events))

    def test_none_false_says_so_and_a_log_without_any_shows_nothing(self):
        self.assertIn("Shadow false approvals: none", stats([spent("1", "build"), shadow("1"), merged("1")]))
        self.assertNotIn("Shadow", stats([spent("1", "build"), merged("1")]))


def sized(key, size):
    return {"type": "sized", "repo": "a", "key": f"prep-{key}", "size": size}


def tasks(key, verdict):
    return {"type": "step", "repo": "a", "key": key, "step": "tasks", "state": "done", "verdict": verdict}


class OldSteps(unittest.TestCase):
    """Old logs hold the four old step names. The text is what workshop printed for these events while it shipped those steps."""

    TEXT = """Work items finished: 1
First pass: 1 of 1
First pass by the machine: 1 of 1
Average cost per work item (API-equivalent USD): $8.00 (delivery $1.00, prepare $7.00)
Rounds per work item: 1.00
Sent back, by sender:
  you: 1 (0.25 per work item)
Sent back, by cause:
  your-review: unset 1
Interventions per work item: 1.00 (4 in all)
Where you stepped in:
  1 x answer at requirements
  1 x answer at design
  1 x answer at grill-plan
  1 x answer at draft-plan
By step:
  build: 1 rounds, 100 tokens in, 10 out, 1.0 min, $1.00
  design: 1 rounds, 100 tokens in, 10 out, 1.0 min, $3.00
  draft-plan: 2 rounds, 200 tokens in, 20 out, 2.0 min, $2.50
  grill-plan: 2 rounds, 200 tokens in, 20 out, 2.0 min, $4.50
  requirements: 1 rounds, 100 tokens in, 10 out, 1.0 min, $4.00
By model:
  not recorded: 7 rounds, 700 tokens in, 70 out, 7.0 min, $15.00
By repo:
  a: 7 rounds, 700 tokens in, 70 out, 7.0 min, $15.00
By work item:
  a/1: 3 rounds, 300 tokens in, 30 out, 3.0 min, $8.00
  a/2: 1 rounds, 100 tokens in, 10 out, 1.0 min, $1.00
  a/3: 2 rounds, 200 tokens in, 20 out, 2.0 min, $4.00
  a/4: 1 rounds, 100 tokens in, 10 out, 1.0 min, $2.00
Prepare cost by size:
  M, drafted then talked: 3 work items, $2.33 each, 1 with tasks BLOCKED
  L: 1 work items, $7.00 each, 0 with tasks BLOCKED
Cost split by step, finished work items:
  build: 1.00 rounds per work item × 110 tokens per round × $9090.91 per million tokens
  design: 1.00 rounds per work item × 110 tokens per round × $27272.73 per million tokens
  requirements: 1.00 rounds per work item × 110 tokens per round × $36363.64 per million tokens"""

    def test_old_events_read_as_they_did(self):
        steps = ("requirements", "design", "grill-plan", "draft-plan")
        log = [
            sized("1", "L"), spent("prep-1", "requirements", 4.0), spent("prep-1", "design", 3.0),
            sized("2", "M"), spent("prep-2", "draft-plan", 1.0),
            sized("3", "M"), spent("prep-3", "draft-plan", 1.5), spent("prep-3", "grill-plan", 2.5),
            sized("4", "M"), spent("prep-4", "grill-plan", 2.0),
            *({"type": "step", "repo": "a", "key": f"prep-{n}", "step": step, "state": "done", "verdict": "READY"} for n, step in enumerate(steps, 1)),
            *({"type": "intervened", "repo": "a", "key": f"prep-{n}", "step": step, "what": "answer"} for n, step in enumerate(steps, 1)),
            {"type": "step", "repo": "a", "key": "4", "step": "tasks", "state": "done", "verdict": "BLOCKED"},
            spent("1", "build", 1.0), {"type": "rework", "repo": "a", "key": "1"}, done("1"),
        ]
        self.assertEqual(stats([{"at": f"2026-12-01T10:{n:02d}:00Z"} | e for n, e in enumerate(log)]), self.TEXT)


class PrepareBySize(unittest.TestCase):
    def block(self, events, title="Prepare cost by size:"):
        lines = stats(events).splitlines()
        start = lines.index(title) + 1
        return [line.strip() for line in lines[start : start + next((n for n, line in enumerate(lines[start:]) if not line.startswith("  ")), len(lines))]]

    def test_each_size_has_its_work_items_cost_and_blocked_count(self):
        events = [
            sized("1", "S"), spent("1", "tasks", usd=9.0), tasks("1", "BLOCKED"), tasks("1", "BLOCKED"),
            sized("2", "S"), spent("prep-2", "size", usd=0.5),
            sized("3", "L"), sized("3", "M"), spent("prep-3", "size", usd=0.5), spent("prep-3", "grill-plan", usd=3.5), tasks("3", "READY"),
            spent("prep-4", "design", usd=2.0),
        ]
        self.assertEqual(self.block(events), [
            "S: 2 work items, $0.25 each, 1 with tasks BLOCKED",
            "M: 1 work items, $4.00 each, 0 with tasks BLOCKED",
            "unsized: 1 work items, $2.00 each, 0 with tasks BLOCKED",
        ])

    def test_drafted_work_items_are_shown_apart_from_talked_ones(self):
        running = {"type": "step", "repo": "a", "key": "prep-3", "step": "draft-plan", "state": "running"}
        events = [sized("1", "M"), spent("prep-1", "grill-plan", usd=4.0), sized("2", "M"), spent("prep-2", "draft-plan", usd=1.0), sized("3", "M"), running]
        self.assertEqual(self.block(events), [
            "M: 1 work items, $4.00 each, 0 with tasks BLOCKED",
            "M, drafted: 2 work items, $0.50 each, 0 with tasks BLOCKED",
        ])

    def test_a_draft_that_became_a_talk_is_counted_on_its_own(self):
        events = [sized("1", "M"), spent("prep-1", "draft-plan", usd=1.0), sized("2", "M"), spent("prep-2", "draft-plan", usd=1.0), spent("prep-2", "grill-plan", usd=3.0)]
        self.assertEqual(self.block(events), [
            "M, drafted: 1 work items, $1.00 each, 0 with tasks BLOCKED",
            "M, drafted then talked: 1 work items, $4.00 each, 0 with tasks BLOCKED",
        ])

    def test_old_and_new_step_names_give_one_row_for_each_kind(self):
        events = []
        talks = (("requirements", "design"), ("grill-plan",), ("interview-work-item",), ("interview-work-item-requirements", "interview-work-item-design"))
        drafts = (("draft-plan",), ("write-work-item",), ("write-work-item-requirements", "write-work-item-design"))
        both = (("draft-plan", "grill-plan"), ("draft-plan", "interview-work-item"), ("write-work-item", "interview-work-item-requirements"), ("write-work-item-design", "interview-work-item-design"))
        for key, steps in enumerate((*talks, *drafts, *both)):
            events += [sized(str(key), "M"), *(spent(f"prep-{key}", step, usd=2.0 / len(steps)) for step in steps)]
        self.assertEqual(self.block(events), [
            "M: 4 work items, $2.00 each, 0 with tasks BLOCKED",
            "M, drafted: 3 work items, $2.00 each, 0 with tasks BLOCKED",
            "M, drafted then talked: 4 work items, $2.00 each, 0 with tasks BLOCKED",
        ])

    def test_staged_work_items_are_shown_apart_from_talked_ones(self):
        events = [sized("1", "L"), spent("prep-1", "requirements", usd=4.0), spent("prep-1", "design", usd=4.0), sized("2", "L"), spent("prep-2", "outline", usd=1.0), spent("prep-2", "explore-2", usd=2.0), spent("prep-2", "join", usd=3.0)]
        self.assertEqual(self.block(events), [
            "L: 1 work items, $8.00 each, 0 with tasks BLOCKED",
            "L, staged: 1 work items, $6.00 each, 0 with tasks BLOCKED",
        ])

    def test_each_sub_topic_depth_has_its_cost_and_minutes_per_sub_topic(self):
        events = [sized("1", "L"), spent("prep-1", "outline"), spent("prep-1", "explore-2", usd=2.0), spent("prep-1", "explore-2", usd=1.0), spent("prep-1", "light-3", usd=1.0), sized("2", "L"), spent("prep-2", "light-1", usd=3.0), spent("prep-2", "join")]
        self.assertEqual(self.block(events, "Prepare cost by sub-topic depth:"), [
            "light: 2 sub-topics, $2.00 each, 1.0 min each",
            "explore: 1 sub-topics, $3.00 each, 2.0 min each",
        ])
        self.assertNotIn("by sub-topic depth", stats([sized("1", "L"), spent("prep-1", "design")]))

    def test_an_unpriced_round_is_said(self):
        self.assertIn("plus unpriced", self.block([sized("1", "L"), spent("prep-1", "design", usd=None)])[0])

    def test_a_log_with_no_preparing_says_nothing(self):
        self.assertNotIn("by size", stats([spent("1", "build")]))


def rated(key, risk, by="you"):
    return {"type": "rated", "repo": "a", "key": f"prep-{key}", "risk": risk, "by": by, "suggested": "high"}


def reviewed(key, risk):
    return {**shadow(key), "reviewer": risk and {"risk": risk, "safe": [], "confidence": 9}}


class RatedRisk(unittest.TestCase):
    LOG = [
        spent("1", "build"),
        rated("1", "medium"), reviewed("1", "medium"),
        rated("2", "low", "label"), reviewed("2", "high"),
        rated("3", "high"), reviewed("3", "low"),
    ]

    def block(self, events):
        lines = stats(events).splitlines()
        start = lines.index("Rated risk against what review found:") + 1
        return lines[start : next((n for n, line in enumerate(lines) if n >= start and not line.startswith("  ")), len(lines))]

    def test_each_rated_risk_says_whether_review_agreed(self):
        self.assertEqual(self.block(self.LOG), [
            "  low: 1 compared, 0 matched, 1 rated too low, 0 rated too high",
            "  medium: 1 compared, 1 matched, 0 rated too low, 0 rated too high",
            "  high: 1 compared, 0 matched, 0 rated too low, 1 rated too high",
        ])

    def test_the_data_has_the_same_figures(self):
        self.assertEqual(stats_data(self.LOG)["risk_review"], {
            "rated": {
                "low": {"compared": 1, "matched": 0, "too_low": 1, "too_high": 0},
                "medium": {"compared": 1, "matched": 1, "too_low": 0, "too_high": 0},
                "high": {"compared": 1, "matched": 0, "too_low": 0, "too_high": 1},
            },
            "by_default": {},
            "not_reviewed": 0,
        })

    def test_a_log_with_no_rating_shows_nothing(self):
        for events in ([], [spent("1", "build"), reviewed("1", "low")]):
            self.assertEqual(stats_data(events)["risk_review"], {"rated": {}, "by_default": {}, "not_reviewed": 0})
        self.assertNotIn("Rated risk", stats([spent("1", "build"), reviewed("1", "low")]))

    def test_a_work_item_is_compared_once_by_its_last_rating_and_review(self):
        events = [
            spent("1", "build"), rated("1", "high"), rated("1", "medium"),
            then("claimed", "1"), reviewed("1", "low"), then("rework", "1"), reviewed("1", "high"),
            then("claimed", "1"), reviewed("1", "medium"), reviewed("1", None),
        ]
        self.assertEqual(self.block(events), ["  medium: 1 compared, 1 matched, 0 rated too low, 0 rated too high"])

    def test_a_rated_work_item_review_never_rated_is_counted_apart(self):
        events = [
            spent("1", "build"),
            rated("1", "low"), reviewed("1", None),
            rated("2", "low"), shadow("2"),  # from before the event had a reviewer
            rated("3", "high"),
            reviewed("4", "high"),  # never rated
        ]
        self.assertEqual(self.block(events), ["  Rated, not yet reviewed: 3"])
        self.assertEqual(stats_data(events)["risk_review"], {"rated": {}, "by_default": {}, "not_reviewed": 3})

    def test_a_default_rating_is_shown_apart(self):
        events = [spent("1", "build"), rated("1", "low"), reviewed("1", "low"), rated("2", "low", "default"), reviewed("2", "medium")]
        self.assertEqual(self.block(events), [
            "  low: 1 compared, 1 matched, 0 rated too low, 0 rated too high",
            "  low, by default: 1 compared, 0 matched, 1 rated too low, 0 rated too high",
        ])
        self.assertEqual(stats_data(events)["risk_review"]["by_default"], {"low": {"compared": 1, "matched": 0, "too_low": 1, "too_high": 0}})


def on(kind, key, month, day, hour, minute=0, repo="a", **fields):
    """An event at a UTC time in 2026."""
    return {"at": f"2026-{month:02}-{day:02}T{hour:02}:{minute:02}:00Z", **logged_as(kind), "repo": repo, "key": key, **fields}


def utc(month, day, hour, minute=0):
    return datetime(2026, month, day, hour, minute, tzinfo=UTC).timestamp()


def cost(key, month, day, usd, repo="a"):
    return {**spent(key, "build", usd, repo), "at": f"2026-{month:02}-{day:02}T08:00:00Z"}


def delivery(key, month, day, queued=None, ready=None, changed=0, pr=None):
    """Claimed at 09:00, drafted at 11:00, merged at 15:00 and seen by a tick later."""
    pr = f"https://x.test/o/r/pull/{pr or key}"
    return [
        on("claimed", key, month, day, 9, queued_at=queued),
        on("step", key, month, day, 11, step="open-pr", state="done", pr=pr),
        on("finished", key, month, day, 11, 30, pr=pr),
        on("merged", key, month, day, 16, by="me", approved=True, merged_at=utc(month, day, 15), ready_at=ready, changed=changed),
    ]


def failed(key, month, day, verdict="FAILED"):
    return on("step", key, month, day, 17, step="after-merge", state="done", verdict=verdict)


def later(kind, key, repo="a", **fields):
    return on(kind, key, 11, 20, 9, repo=repo, pr=f"https://x.test/o/r/pull/{key}", **fields)


class Outcomes(unittest.TestCase):
    LOG = [
        cost("prep-1", 10, 4, 2.0), cost("1", 10, 5, 3.0),
        *delivery("1", 10, 5, queued=utc(10, 5, 7), ready=utc(10, 5, 12)),
        cost("ci-1", 10, 5, 1.0), cost("ci-1", 10, 5, 50.0, repo="b"),
        cost("2", 10, 6, 4.0), *delivery("2", 10, 6, ready=utc(10, 6, 14), changed=40),
        on("after_merge", "2", 10, 6, 16), failed("2", 10, 6), failed("2", 10, 6, "PASS"),
        cost("3", 11, 2, None), cost("reply-3", 11, 2, 5.0), cost("conflict-3", 11, 2, 1.0),
        *delivery("3", 11, 2, changed=10), on("after_merge", "3", 11, 2, 16), failed("3", 11, 2, "PASS"),
        cost("4", 11, 3, 2.0), *delivery("4", 11, 3, changed=30),
        cost("5", 11, 4, 2.0), *delivery("5", 11, 4, changed=None),
        *(later("followed_up", "1", fix=f"https://x.test/o/r/pull/{n}") for n in (20, 21)),  # one PR, however many fixes
        later("reopened", "1"), later("reverted", "4", commit="c"), later("reverted", "4", repo="b", commit="c"),
    ]

    def block(self, events):
        lines = stats(events).splitlines()
        start = lines.index("Outcomes by month merged:")
        return lines[start : next(n for n, line in enumerate(lines) if n > start and not line.startswith("  "))]

    def test_each_month_has_its_cost_beside_its_quality(self):
        self.assertEqual(self.block(self.LOG), [
            "Outcomes by month merged:",
            "  2026-10: 2 PRs merged, $5.00 each",
            "    Merged unchanged: 1 of 2, the rest by a median of 40 lines",
            "    Lead time, medians: queued to draft 3.0 h, draft to ready 2.0 h, ready to merged 2.0 h, in all 7.0 h",
            "    After merge: 1 of 1 failed their checks, 1 work items reopened, 1 followed by a fix, 0 reverted",
            "  2026-11: 3 PRs merged, $3.33 each plus unpriced",
            "    Merged unchanged: 0 of 2, the rest by a median of 20 lines, 1 not measured",
            "    Lead time, medians: queued to draft 2.0 h, in all 6.0 h",
            "    After merge: 0 of 1 failed their checks, 0 work items reopened, 0 followed by a fix, 1 reverted",
        ])

    def test_a_line_from_before_changes_were_counted_is_not_unchanged(self):
        events = [spent("1", "build"), on("merged", "1", 11, 2, 9, by="me", approved=True, head="h")]
        self.assertEqual(self.block(events)[1:], ["  2026-11: 1 PRs merged, $0.50 each", "    Merged unchanged: 1 not measured", "    After merge: 0 of 0 failed their checks, 0 work items reopened, 0 followed by a fix, 0 reverted"])

    def test_a_work_item_that_merged_twice_splits_its_spend_by_when(self):
        events = [
            cost("1", 10, 4, 3.0), *delivery("1", 10, 5, pr="7"),
            cost("prep-1", 11, 1, 1.0), cost("1", 11, 1, 4.0), *delivery("1", 11, 2, pr="8"),
            cost("1", 11, 9, 2.0),  # after the last merge, so it's the last one's
        ]
        found = [line for line in self.block(events) if "PRs merged" in line]
        self.assertEqual(found, ["  2026-10: 1 PRs merged, $3.00 each", "  2026-11: 1 PRs merged, $7.00 each"])

    def test_without_a_ready_time_from_github_your_own_marking_counts(self):
        events = [spent("1", "build"), *delivery("1", 11, 2), on("ready", "1", 11, 2, 12)]
        self.assertIn("draft to ready 1.0 h, ready to merged 3.0 h", self.block(events)[3])

    def test_a_log_with_no_merges_shows_nothing(self):
        self.assertNotIn("Outcomes", stats([spent("1", "build"), done("1")]))


class SendBacksPerMerged(unittest.TestCase):
    LOG = [
        # Week of 9 November: 1 is clean, and 2 was sent back three times, once on an attempt before this one.
        on("claimed", "2", 11, 9, 1), on("sent_to", "2", 11, 9, 2, sender="qa", verdict="FAILED"),
        *delivery("1", 11, 10),
        on("claimed", "2", 11, 10, 1), on("sent_to", "2", 11, 10, 2, sender="ai-review", verdict="CHANGES_NEEDED"), on("sent_to", "2", 11, 10, 3, sender="ci", verdict="FAILED"),
        on("sent_to", "2", 11, 10, 4, sender="approve", verdict="REJECTED"), on("rework", "2", 11, 10, 5),
        *delivery("2", 11, 11),
        # Week of 16 November. 4 never merged.
        on("claimed", "3", 11, 16, 1), on("sent_to", "3", 11, 16, 2, sender="proof", verdict="FAILED"), *delivery("3", 11, 17),
        on("claimed", "4", 11, 16, 1), on("sent_to", "4", 11, 16, 2, sender="qa", verdict="FAILED"),
    ]
    WEEKS = {"2026-11-09": {"merged": 2, "send_backs": 3, "per_ticket": 1.5}, "2026-11-16": {"merged": 1, "send_backs": 1, "per_ticket": 1.0}}

    def test_each_week_of_merges_has_its_send_backs_by_a_step(self):
        self.assertEqual(stats_data(self.LOG)["send_backs_per_merged"], self.WEEKS)

    def test_the_text_has_the_same(self):
        lines = stats([spent("1", "build"), *self.LOG]).splitlines()
        start = lines.index("Send-backs per merged work item, by week merged:")
        self.assertEqual(lines[start + 1 : start + 3], ["  2026-11-09: 1.50 (3 over 2 merged)", "  2026-11-16: 1.00 (1 over 1 merged)"])

    def test_a_work_item_that_merged_twice_splits_its_send_backs_by_when(self):
        events = [
            on("sent_to", "1", 11, 9, 1, sender="qa", verdict="FAILED"), *delivery("1", 11, 10, pr="7"),
            on("sent_to", "1", 11, 16, 1, sender="qa", verdict="FAILED"), *delivery("1", 11, 17, pr="8"),
        ]
        self.assertEqual([n["send_backs"] for n in stats_data(events)["send_backs_per_merged"].values()], [1, 1])


class Stats(unittest.TestCase):
    def test_nothing_yet(self):
        self.assertEqual(stats([]), "Nothing recorded yet.")

    def test_counts_across_runs_and_repos(self):
        events = [spent("1", "build"), spent("1", "verify"), {"type": "finished", "repo": "a", "key": "1"}]
        events += [spent("2", "build", repo="b"), spent("2", "verify", repo="b"), spent("2", "build", repo="b"), {"type": "finished", "repo": "b", "key": "2"}]
        text = stats(events)
        self.assertIn("Work items finished: 2", text)
        self.assertIn("First pass: 1 of 2", text)
        self.assertIn("build: 3 rounds, 300 tokens in, 30 out, 3.0 min, $1.50", text)
        self.assertIn("  b: 3 rounds", text)
        self.assertIn("Average cost per work item (API-equivalent USD): $1.25", text)

    def test_a_budget_stop_is_its_own_kind(self):
        events = [spent("1", "build"), {"type": "held", "held_as": "wait", "repo": "a", "key": "1", "reason": "It has spent $23.10 of its $20.00 budget: build $23.10."}]
        self.assertIn("Why runs stopped:\n  1 x budget", stats(events))

    def test_an_expired_login_is_its_own_kind(self):
        events = [spent("1", "build"), {"type": "held", "held_as": "stop", "repo": "a", "key": "1", "reason": "login: preflight failed, so qa didn't run. See /x/qa.md."}]
        self.assertIn("Why runs stopped:\n  1 x login", stats(events))

    def test_spend_by_model_for_tuning_choices(self):
        text = stats([{**spent("1", "plan"), "model": "claude-haiku-5-5"}, {**spent("1", "build"), "model": "claude-opus-5-5"}, spent("2", "old")])
        self.assertIn("  claude-haiku-5-5: 1 rounds", text)
        self.assertIn("  not recorded: 1 rounds", text)

    def test_preparing_counts_towards_its_work_item(self):
        events = [spent("prep-1", "design"), spent("1", "build"), {"type": "finished", "repo": "a", "key": "1"}, {"type": "prepared", "repo": "a", "key": "prep-1"}]
        text = stats(events)
        self.assertIn("  a/1: 2 rounds, 200 tokens in, 20 out, 2.0 min, $1.00", text)
        self.assertIn("Work items finished: 1", text)
        self.assertIn("Average cost per work item (API-equivalent USD): $1.00", text)

    def test_a_round_that_stopped_to_ask_isnt_rework(self):
        events = [{**spent("1", "plan"), "asked": True}, spent("1", "plan"), {"type": "finished", "repo": "a", "key": "1"}]
        self.assertIn("First pass: 1 of 1", stats(events))

    def test_an_unfinished_run_counts_in_spend_only(self):
        text = stats([spent("1", "plan")])
        self.assertIn("Work items finished: 0", text)
        self.assertNotIn("First pass", text)

    def test_an_unknown_model_is_flagged_and_why_runs_stopped_is_listed(self):
        text = stats([spent("1", "plan", usd=None), {"type": "held", "held_as": "stop", "repo": "a", "key": "1", "reason": "Agent gone"}])
        self.assertIn("plus unpriced", text)
        self.assertIn("1 x other", text)

    def test_merges_without_approval_are_counted_per_repo(self):
        merges = [at("merged", "1", 9, 10, by="me", approved=False), at("merged", "2", 9, 10, by="me", approved=True)]
        self.assertIn("  a: 1", stats([spent("1", "plan"), *merges]))

    def test_first_pass_by_the_machine_leaves_your_feedback_out(self):
        text = stats(LOG)
        self.assertIn("Work items finished: 7", text)
        self.assertIn("First pass: 2 of 7", text)  # only 1 and 7 ran no step twice
        self.assertIn("First pass by the machine: 3 of 7", text)  # 1, the gate rejection and the rework

    def test_send_backs_are_counted_by_sender_and_a_rejection_only_once(self):
        lines = stats(LOG).splitlines()
        for who in ("ai-review", "qa", "ci", "copilot"):
            self.assertIn(f"  {who}: 1 (0.14 per work item)", lines)
        self.assertIn("  you: 3 (0.43 per work item)", lines)  # two rejected gates, one by ci, and a rework
        self.assertIn("Rounds per work item: 1.71", lines)

    def test_prepare_is_shown_apart_from_delivery(self):
        self.assertIn("Average cost per work item (API-equivalent USD): $1.00 (delivery $0.86, prepare $0.14)", stats(LOG))

    def test_cost_splits_into_rounds_tokens_and_price(self):
        text = stats(LOG)
        self.assertIn("  build: 1.71 rounds per work item × 110 tokens per round × $4545.45 per million tokens\n", text)
        self.assertIn("  design: 0.14 rounds per work item × 110 tokens per round × $9090.91 per million tokens", text)

    def test_unpriced_and_empty_rounds_in_the_split(self):
        events = [spent("1", "plan"), spent("1", "plan", usd=None), spent("1", "build", usd=None), {**spent("1", "idle", usd=0), "tokens_in": 0, "tokens_out": 0}]
        text = stats([*events, done("1")])
        self.assertIn("$4545.45 per million tokens, plus unpriced", text)
        self.assertIn("  build: 1.00 rounds per work item × 110 tokens per round × unpriced", text)
        self.assertIn("  idle: 1.00 rounds per work item × 0 tokens per round × $0.00 per million tokens", text)

    def test_cache_writes_and_setup_cover_only_rounds_that_record_them(self):
        new = {**spent("1", "ai-review"), "cache_write_5m": 10, "cache_write_1h": 30, "setup_tokens": 20_000}
        text = stats([spent("1", "ai-review"), new, {**new, "setup_tokens": 22_000}, spent("1", "build")])
        self.assertIn("Cache writes by step:\n  ai-review: 40% of input (5m 10%, 1h 30%)\nSetup tokens by step:\n  ai-review: 21,000 before (2)", text)
        after = {**new, "setup_tokens": 12_000, "launch": "trimmed"}
        self.assertIn("  ai-review: 21,000 before (2), 12,000 after (1)", stats([new, {**new, "setup_tokens": 22_000}, after]))
        self.assertIn("  ai-review: 12,000 after (1)", stats([after]))
        old = stats([spent("1", "build")])
        self.assertNotIn("Cache writes", old)
        self.assertNotIn("Setup tokens", old)
        self.assertNotIn("Sent back", old)

    def test_peak_context_by_step_covers_only_step_ends_that_record_it(self):
        def ended(step, **extra):
            return {"type": "step", "repo": "a", "key": "1", "step": step, "state": "done", **extra}

        ends = [ended("build", peak_context=100_000), ended("build", peak_context=180_000), ended("build", peak_context=120_000), ended("build"), ended("qa")]
        self.assertIn("Peak context by step, input tokens:\n  build: median 120,000, max 180,000 (3)", stats([spent("1", "build"), *ends]))
        self.assertNotIn("qa: median", stats([spent("1", "build"), *ends]))
        self.assertNotIn("Peak context", stats([spent("1", "build"), ended("build")]))

    def test_stops_are_grouped_by_kind(self):
        reasons = [
            "Agent ws-a has gone, so build didn't finish.",
            "build ran past its time limit. Look at agent ws-a.",
            "Agent ws-a showed nothing new for 20 minutes, with no new commit, while herdr said it was working. Its pane: Allow Copilot?",
            "build passed its deadline of 90 minutes, twice its time limit. It had said unknown for 90 minutes.",
            "ai-review still says CHANGES_NEEDED after 2 rounds. See /r.md.",
            "reply still says LATER after 3 tries. See /r.md.",
            "CI still fails. See /ci.md.",
            "CI hasn't finished after 60 minutes.",
            "No checks ran on the fix.",
            "CI needs something only a person can do. See /fix-ci.md.",
            "ci failed: gh pr failed",
            "Copilot hasn't reviewed the draft after 20 minutes. Retry asks it again.",
            "copilot failed: gh api failed",
            "Agent ws-a is waiting for an answer in its pane: Allow Copilot?",
            "The work item needs clarifying before it can be built. See /tasks.md.",
            "open-pr failed: HTTP 502",
            "GitHub didn't request a Copilot review, so Copilot isn't on for this repo.",
        ]
        events = [spent("1", "build"), *({"type": "held", "held_as": "stop", "repo": "a", "key": "1", "reason": r} for r in reasons)]
        events += [{"type": "held", "held_as": "wait", "repo": "a", "key": "1", "reason": r} for r in ("tasks asks: Which colour?", "Are these the right tasks to build?", "It's in prod, and it has release steps to do by hand.")]
        listed = stats(events).split("Why runs stopped:\n")[1].splitlines()
        self.assertCountEqual(listed, ["  4 x CI", "  3 x question", "  3 x round cap", "  3 x Copilot", "  1 x agent gone", "  1 x time limit", "  1 x quiet", "  1 x deadline", "  1 x tool error"])

    def test_the_watchs_stops_and_conflicts_have_their_own_kinds(self):
        reasons = [
            "watch: three pushes haven't settled CI. See /ci.md.",
            "watch: three pushes haven't settled the conflict, so workshop won't push a fourth. See /ci.md.",
            "A conflict needs your call. See /fix-conflict.md.",
            "The AI review needs your call. See /ai-review.md.",
            "A merge is still in progress in /w, so nothing was committed or pushed.",
            "fix-conflict failed: herdr agent failed",
            "login: preflight failed, so qa didn't run. See /qa.md.",
        ]
        events = [spent("1", "build"), *({"type": "held", "held_as": "stop", "repo": "a", "key": "1", "reason": r} for r in reasons)]
        self.assertCountEqual(stats(events).split("Why runs stopped:\n")[1].splitlines(), ["  3 x conflict", "  2 x watch", "  1 x login", "  1 x question"])

    def test_words_quoted_in_a_reason_dont_decide_its_kind(self):
        asked = ("What should show when CI still fails?", "Retry a step that ran past its time limit?", "If the agent has gone, so what?")
        events = [spent("1", "build"), *({"type": "held", "held_as": "wait", "repo": "a", "key": "1", "reason": f"tasks asks: {q}"} for q in asked)]
        held = (
            'Agent ws-a is waiting for an answer in its pane: Bash(grep "ran past its time limit" engine.py) Allow?',
            "Rejected at approve: Handle the Copilot case too",
            "Rejected at tasks-ok: this needs clarifying",
            "open-pr failed: CI still fails. No checks ran",
        )
        events += [{"type": "held", "held_as": "stop", "repo": "a", "key": "1", "reason": r} for r in held]
        self.assertCountEqual(stats(events).split("Why runs stopped:\n")[1].splitlines(), ["  4 x question", "  2 x rejected", "  1 x tool error"])



class Analysis(unittest.TestCase):
    def test_an_analysis_run_is_counted_apart_from_the_work_items(self):
        log = [spent("1", "build", 2.0), done("1"), spent("2", "write-up", 1.0), {**done("2"), "pipeline": "analysis", "pr": ""}]
        found = stats_data(log)
        self.assertEqual((found["tickets_finished"], found["cost_per_ticket"]["total"]), (1, 2.0))
        self.assertEqual(found["analysis"], {"finished": 1, "cost_per_run": 1.0})
        self.assertIn("Analysis runs finished: 1, $1.00 each", stats(log))

if __name__ == "__main__":
    unittest.main()
