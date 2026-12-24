"""What the leads cost for each merged ticket, and the log of what the Lead tab spends."""

import isolation  # noqa: F401
import fcntl
import json
import os
import sys
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case  # noqa: E402

from workshop import events, lead, transcripts  # noqa: E402
from workshop.features import lead_cost  # noqa: E402
from workshop.stats import stats, stats_data  # noqa: E402

USAGE = {"input_tokens": 1000, "output_tokens": 100}


def on(day, kind, key="1", **fields):
    """An event at noon in November 2026, where the 9th is a Monday."""
    return {"at": f"2026-11-{day:02}T12:00:00Z", "type": kind, "repo": "a", "key": key, **fields}


def spent(day, usd, step="lead-chat", **fields):
    return on(day, "spent", "lead", **{"step": step, "turns": 1, "model": "m", "tokens_in": 1, "tokens_out": 1, "minutes": 1.0, "usd": usd} | fields) | {"repo": "workshop"}


def merged(day, key):
    return [on(day, "claimed", key), on(day, "step", key, step="ci", pr=f"https://x.test/{key}"), on(day, "merged", key)]


class Figures(unittest.TestCase):
    LOG = [*merged(10, "1"), *merged(11, "2"), spent(10, 6.0), spent(12, 2.0, step="workstream-lead"), *merged(17, "3"), spent(18, 9.0)]

    def test_two_weeks_with_their_own_cost(self):
        self.assertEqual(stats_data(self.LOG)["lead_cost_per_merged"], {"2026-11-09": {"merged": 2, "usd": 8.0, "per_ticket": 4.0}, "2026-11-16": {"merged": 1, "usd": 9.0, "per_ticket": 9.0}})

    def test_the_text_has_the_same(self):
        lines = stats(self.LOG).splitlines()
        start = lines.index("Lead cost per merged ticket, by week merged:")
        self.assertEqual(lines[start + 1 : start + 3], ["  2026-11-09: $4.00 ($8.00 over 2 merged)", "  2026-11-16: $9.00 ($9.00 over 1 merged)"])

    def test_a_week_with_no_spend_logged_is_null_and_one_with_no_merge_has_no_figure(self):
        log = [*merged(10, "1"), spent(18, 9.0)]
        self.assertEqual(stats_data(log)["lead_cost_per_merged"], {"2026-11-09": {"merged": 1, "usd": None, "per_ticket": None}, "2026-11-16": {"merged": 0, "usd": 9.0, "per_ticket": None}})
        self.assertIn("  2026-11-09: not logged (1 merged)\n  2026-11-16: none merged ($9.00 over 0 merged)", stats(log))

    def test_a_turn_with_no_price_counts_at_the_dearest_rate(self):
        self.assertEqual(stats_data([spent(10, None, usd_capped=3.0)])["lead_cost_per_merged"]["2026-11-09"]["usd"], 3.0)

    def test_the_figures_per_ticket_leave_it_out(self):
        without = [e for e in self.LOG if e["type"] != "spent"] + [on(10, "spent", step="build", turns=1, model="m", tokens_in=1, tokens_out=1, minutes=1.0, usd=1.0)]
        for name in ("cost_per_ticket", "rounds_per_ticket"):
            self.assertEqual(stats_data([*without, spent(10, 6.0)])[name], stats_data(without)[name], name)


class Collected(Case):
    def setUp(self):
        super().setUp()
        patch = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.root / "claude")})
        patch.start()
        self.addCleanup(patch.stop)
        self.now = 1_800_000_000.0
        self.folder = transcripts.transcripts(self.engine.store.root / "lead")

    def turn(self, name, file="s.jsonl"):
        path = self.folder / file
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as out:
            out.write(json.dumps({"type": "assistant", "timestamp": datetime.fromtimestamp(self.now - 1, UTC).isoformat(), "message": {"id": name, "model": "claude-opus-5-5", "usage": USAGE}}) + "\n")

    def collect(self, later=lead_cost.EVERY):
        self.now += later
        lead_cost.tick_last(self.engine, {}, self.engine.store.root)

    def logged(self):
        return [e for e in self.engine.store.history() if e["type"] == "spent"]

    def test_each_turn_is_logged_once_with_those_of_helpers(self):
        self.turn("old")
        self.collect()
        self.assertEqual(self.logged(), [])  # older than the figure
        self.turn("a")
        self.turn("b", "s/subagents/agent-1.jsonl")
        self.collect()
        self.collect()
        self.assertEqual([(e["repo"], e["key"], e["step"], e["turns"], e["tokens_in"]) for e in self.logged()], [("workshop", "lead", "lead-chat", 2, 2000)])
        self.turn("c")
        self.collect()
        self.assertEqual([e["turns"] for e in self.logged()], [2, 1])

    def test_it_reads_once_an_hour(self):
        self.collect()
        self.turn("a")
        self.collect(later=lead_cost.EVERY - 1)
        self.assertEqual(self.logged(), [])
        self.collect(later=1)
        self.assertEqual(len(self.logged()), 1)

    def test_a_second_tick_at_the_same_time_logs_nothing(self):
        self.collect()
        self.turn("a")
        with (self.engine.store.root / lead_cost.LOCK).open("a") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            self.collect()
        self.assertEqual(self.logged(), [])
        self.collect()
        self.assertEqual(len(self.logged()), 1)

    def test_the_daily_cap_of_the_lead_agent_leaves_it_out(self):
        self.collect()
        self.turn("a")
        self.collect()
        self.assertGreater(self.logged()[0]["usd"], 0)
        self.assertEqual(lead.spent_today(self.engine), 0)

    def test_the_event_has_the_fields_its_type_names(self):
        self.collect()
        self.turn("a")
        self.collect()
        self.assertEqual(set(self.logged()[0]) - {"at", "type", "repo", "key"} - {*events.EVENTS["spent"].required, *events.EVENTS["spent"].optional}, set())


if __name__ == "__main__":
    unittest.main()
