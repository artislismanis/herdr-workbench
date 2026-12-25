"""The figures of the questions page, and the tick that logs them once a day."""

import isolation  # noqa: F401
import contextlib
import fcntl
import io
import json
import os
import random
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from cli_patch import cli_patch  # noqa: E402
from test_trial_verdict import arms, old, run  # noqa: E402
from workshop import events as event_table  # noqa: E402
from workshop.__main__ import main  # noqa: E402
from workshop.boardview import WORK  # noqa: E402
from workshop.features import otel, trial, week_figures  # noqa: E402
from workshop.stats import _merges, _waits, stats_data  # noqa: E402
from workshop.store import Store  # noqa: E402

DAY = 86400
MONDAY = int(datetime(2026, 12, 21, tzinfo=UTC).timestamp())  # so each 7 days are one week of `workshop stats`
NOW = MONDAY + 9 * 3600
WORDS = "ai-review asks: my own words"


def ev(at, kind, key, **fields):
    return {"at": f"{datetime.fromtimestamp(at, UTC):%Y-%m-%dT%H:%M:%SZ}", "type": kind, "repo": "a", "key": key, **fields}


def spent(at, key, usd=1.0, step="build", minutes=10):
    return ev(at, "spent", key, step=step, usd=usd, minutes=minutes, tokens_in=1, tokens_out=1)


def work_item(at, key, usd=1.0, claimed=True):
    """One work item that merged two hours after its claim."""
    return [*([ev(at, "claimed", key)] if claimed else []), spent(at + 60, key, usd), ev(at + 7200, "merged", key)]


def weeks(this, last, now_usd=1.0, before_usd=1.0, **more):
    """So many merged work items in the last 7 days and in the 7 before."""
    return [e for back, count, usd in ((14, last, before_usd), (7, this, now_usd)) for n in range(count) for e in work_item(MONDAY - back * DAY + n * 3600, f"{back}{n:03}", usd, **more)]


def rows(log, now=NOW):
    return {(one["question"], one["row"]): one for one in week_figures.rows(sorted(log, key=lambda e: e["at"]), now, WORK)}


def made_up(count):
    """Logs with every kind of event the figures read, some of it at midnight or outside both weeks."""
    dice = random.Random(1201)
    for _ in range(count):
        log = []
        for n in range(dice.randint(0, 60)):
            key, at = dice.choice((f"{n}", f"{n}", f"prep-{n}", f"rev-{n}", f"ci-{n}")), MONDAY - dice.randint(-1, 15) * DAY + dice.choice((0, dice.randint(0, DAY)))
            log += [ev(at, "claimed", key)] if dice.random() < 0.9 else []
            log += [spent(at + dice.randint(0, DAY), key, dice.choice((None, 0.5, 2.0)), dice.choice(("build", "qa-fix", "ai-review")), dice.randint(0, 50)) for _ in range(dice.randint(0, 4))]
            if dice.random() < 0.5:
                log += [ev(at + 5, "sent_to", key, step="build", by="check", sender=dice.choice(("ai-review", "qa")), verdict=dice.choice(("CHANGES_NEEDED", "REJECTED"))), ev(at + 6, "send_back_cause", key, source="ai-review", causes=["tests", dice.choice(("docs", "other"))])]
            if dice.random() < 0.5:
                log += [ev(at + 7, "stop", key, reason=WORDS, reason_code=dice.choice(("question", "budget", "rule"))), ev(at + dice.randint(8, DAY), "intervened", key, what="retry", step="")]
            if dice.random() < 0.8:
                when, end = at + dice.randint(0, DAY), dice.choice(("merged", "merged", "dropped"))
                log.append(ev(when, end, key.removeprefix("prep-") if end == "merged" else key, reason=""))
        yield sorted(log, key=lambda e: e["at"])


class Figures(unittest.TestCase):
    def test_each_figure_is_the_one_of_workshop_stats_for_the_events_of_the_same_days(self):
        compared = 0
        for log in made_up(80):
            found = rows(log)
            for side, days in (("now", ("2026-12-14", "2026-12-21")), ("before", ("2026-12-07", "2026-12-14"))):
                same = [e for e in log if days[0] <= e["at"][:10] < days[1]]
                past = [e for e in log if e["at"][:10] < days[1]]
                data, whole = stats_data(same, WORK), stats_data(past, WORK)
                merges = [m for m in _merges(past) if m.event["at"][:10] >= days[0]]
                merged = sum(week["merged"] for week in data["send_backs_per_merged"].values())
                work_items = {f"a/{m.key}" for m in merges}
                ends = {f"a/{e['key'].removeprefix('prep-')}": (e["type"], e["at"][:10]) for e in past if e["type"] in ("claimed", "dropped") and not e["key"].startswith(("rev-", "ci-"))}
                dropped = {name for name, end in ends.items() if end[0] == "dropped" and end[1] >= days[0]} - work_items
                paid, lost = sum(e["usd"] or 0 for m in merges for e in m.spent), sum(whole["by_ticket"].get(name, {"usd": 0})["usd"] for name in dropped)
                waited = sum(seconds for seconds, _ in _waits(same, WORK)) / 60
                causes = {f"{source}: {cause}": n for source, some in data["send_back_causes"].items() for cause, n in some.items()}
                step = found["cost", 3]["figure"].removeprefix("Dearest step: ")

                def each(total):
                    return round(total / merged, 4) if merged else None

                wanted = {
                    ("finish", 1): round(merged / 7, 4),
                    ("rework", 1): each(sum(n for who, n in data["sent_back"].items() if who != "you")),
                    ("rework", 5): sum(some.get("unset", 0) for some in data["send_back_causes"].values()),
                    ("stops", 1): each(sum(data["stops"].values())),
                    ("cost", 1): each(paid),
                    ("cost", 2): round(100 * lost / (paid + lost), 4) if paid + lost else None,
                    ("cost", 3): None if step == "none" else each(sum(e["usd"] or 0 for m in merges for e in m.spent if e["step"] == step)),
                    **{("time", n): each(waited if name == "waits on you" else data["by_step"].get(name, {"minutes": 0})["minutes"]) for n in (1, 2, 3) if (name := found["time", n]["figure"]) != "none"},
                    **{("rework", n): causes.get(name, 0) for n in (2, 3, 4) if (name := found["rework", n]["figure"]) != "none"},
                    **{("stops", n): data["stops"].get(name, 0) for n in (2, 3, 4) if (name := found["stops", n]["figure"]) != "none"},
                }
                compared += merged
                self.assertEqual({place: found[place][side] for place in wanted}, wanted)
        self.assertGreater(compared, 200)

    def test_the_same_log_gives_the_same_rows_and_no_text_and_a_thin_week_is_never_amber(self):
        places = rows([]).keys()
        for log in made_up(80):
            found = rows(log)
            self.assertEqual((rows(log, NOW + 3600), found.keys()), (found, places))
            self.assertNotIn(WORDS, json.dumps(list(found.values())))
            if min(found["finish", 1]["now"], found["finish", 1]["before"]) < 9.9 / 7:
                self.assertNotIn("worse", [one["state"] for one in found.values()])

    def test_a_quarter_worse_is_amber_in_the_direction_that_is_worse(self):
        merges, spend = ("finish", 1), ("cost", 1)
        for name, place, log, wanted in (
            ("fewer merges by a quarter", merges, weeks(15, 20), "worse"),
            ("fewer by less", merges, weeks(16, 20), "not worse"),
            ("the same", merges, weeks(20, 20), "not worse"),
            ("more", merges, weeks(40, 20), "not worse"),
            ("dearer by a quarter", spend, weeks(11, 13, 1.25, 1.0), "worse"),
            ("dearer by less", spend, weeks(11, 13, 1.24, 1.0), "not worse"),
            ("cheaper", spend, weeks(11, 13, 0.5, 1.0), "not worse"),
            ("a rise from 0", spend, weeks(11, 13, 0.01, 0.0), "worse"),
            ("0 in both", spend, weeks(11, 13, 0.0, 0.0), "not worse"),
        ):
            with self.subTest(name):
                self.assertEqual(rows(log)[place]["state"], wanted)

    def test_under_ten_merges_in_either_week_is_too_few_and_keeps_the_figure(self):
        for this, last, wanted in ((10, 10, "worse"), (9, 10, "too few merges to judge"), (10, 9, "too few merges to judge")):
            found = rows(weeks(this, last, 5.0))["cost", 1]
            self.assertEqual((found["now"], found["before"], found["state"]), (5.0, 1.0, wanted))

    def test_hours_run_from_the_first_claim_and_no_claim_is_no_value(self):
        early = ev(MONDAY - 20 * DAY, "claimed", "7000")
        self.assertEqual(rows(weeks(1, 0))["finish", 2]["now"], 2)
        self.assertEqual(rows([early, *weeks(1, 0)])["finish", 2]["now"], 13 * 24 + 2)
        none = rows(weeks(10, 10, claimed=False))["finish", 2]
        self.assertEqual((none["now"], none["state"]), (None, "not judged"))

    def test_a_round_with_no_price_counts_as_0_and_is_counted(self):
        found = rows([*weeks(3, 0), spent(MONDAY - DAY, "7000", None)])
        self.assertEqual((found["cost", 1]["now"], found["cost", 4]["now"]), (1.0, 1))

    def test_only_a_run_that_ended_with_no_merge_is_in_the_share(self):
        at, log = MONDAY - DAY, weeks(3, 0)
        ended = [spent(at, "50"), ev(at, "dropped", "50", reason="")]
        for name, more, wanted in (("dropped", ended, 25.0), ("then merged", [*ended, ev(at + 9, "merged", "50")], 0), ("still going", [spent(at, "50")], 0), ("a review", [spent(at, "rev-50"), ev(at, "dropped", "rev-50", reason="")], 0)):
            with self.subTest(name):
                self.assertEqual(rows(log + more)["cost", 2]["now"], wanted)

    def test_an_analysis_is_in_neither_spend_figure(self):
        at, log = MONDAY - DAY, weeks(3, 0)

        def go(begun, cell, usd):
            return [ev(begun, "claimed", "50"), ev(begun + 1, "profiled", "50", cell=cell), spent(begun + 2, "50", usd)]

        def analysis(end, **fields):
            return [spent(at, "prep-50", 2.0), *go(at + 10, "analysis-M", 3.0), ev(at + 20, end, "50", **fields)]

        report = analysis("finished", pr="", pipeline="analysis")
        build = [*go(at + 30, "S-low", 1.0), ev(at + 40, "dropped", "50", reason="")]
        for name, more, share in (("dropped", analysis("dropped", reason=""), 0), ("reported", report, 0), ("dropped, then built and dropped", [*analysis("dropped", reason=""), *build], 25.0), ("reported, then built and dropped", [*report, *build], 25.0)):
            with self.subTest(name):
                found = rows(log + more)
                self.assertEqual((found["cost", 1]["now"], found["cost", 2]["now"]), (1.0, share))

    def test_a_work_item_brings_what_it_spent_before_the_week_it_ended_in(self):
        start = MONDAY - 7 * DAY
        ahead = [ev(start - DAY, "claimed", "50"), spent(start - DAY + 1, "prep-50", 2.0), spent(start - DAY + 2, "50", 5.0), ev(start - DAY + 3, "finished", "50", pr="https://github.com/o/r/pull/12"), spent(start - DAY + 4, "ci-12", 3.0)]
        merged, dropped = ev(start + DAY, "merged", "50"), ev(start + DAY, "dropped", "50", reason="")
        again = [*ahead, ev(start - DAY + 5, "merged", "50"), ev(start + 1, "claimed", "50"), spent(start + 2, "50", 4.0), dropped]
        for name, log, spend, share in (
            ("merged", [*ahead, merged], (10.0, None), (0.0, None)),
            ("dropped", [*ahead, dropped, *work_item(start + 2 * DAY, "51", 7.0)], (7.0, None), (50.0, None)),
            ("merged the week before, then a second try dropped", again, (None, 10.0), (100.0, 0.0)),
        ):
            with self.subTest(name):
                found = rows(log)
                self.assertEqual([(found["cost", n]["now"], found["cost", n]["before"]) for n in (1, 2)], [spend, share])

    def test_each_try_counts_once_in_the_week_it_ends(self):
        start = MONDAY - 7 * DAY + 3600

        def go(usd, claimed, ended=0, end=""):
            return [ev(claimed, "claimed", "50"), spent(claimed + 1, "50", usd), *([ev(ended, end, "50", reason="")] if end else [])]

        def one(claimed, end):
            return go(3.0, claimed, start + 3 * DAY, end)

        def two(claimed, first, second):
            return [*go(3.0, claimed, claimed + 2, first), *go(5.0, start + 3 * DAY, start + 3 * DAY + 2, second)]

        inside, across = start + DAY, start - 3 * DAY
        idle = (1.0, 0.0)  # the one merge of $1 that each week has beside the tries
        # Spend for each merge and the share, for this week and then the week before
        for name, log, this, before in (
            ("one try merged, inside", one(inside, "merged"), (2.0, 0.0), idle),
            ("one try merged, across", one(across, "merged"), (2.0, 0.0), idle),
            ("one try dropped, inside", one(inside, "dropped"), (1.0, 75.0), idle),
            ("one try dropped, across", one(across, "dropped"), (1.0, 75.0), idle),
            ("one try still going, inside", one(inside, ""), idle, idle),
            ("one try still going, across", one(across, ""), idle, idle),
            ("merged then dropped, inside", two(inside, "merged", "dropped"), (2.0, 55.5556), idle),
            ("merged then dropped, across", two(across, "merged", "dropped"), (1.0, 83.3333), (2.0, 0.0)),
            ("dropped then merged, inside", two(inside, "dropped", "merged"), (3.0, 33.3333), idle),
            ("dropped then merged, across", two(across, "dropped", "merged"), (3.0, 0.0), (1.0, 75.0)),
            ("dropped, then merged with no new claim, across", [*go(3.0, across, across + 2, "dropped"), ev(start + DAY, "merged", "50")], (2.0, 0.0), idle),
            ("dropped twice, inside", two(inside, "dropped", "dropped"), (1.0, 88.8889), idle),
            ("dropped twice, across", two(across, "dropped", "dropped"), (1.0, 83.3333), (1.0, 75.0)),
            ("merged, second still going, inside", two(inside, "merged", ""), (2.0, 0.0), idle),
            ("merged, second still going, across", two(across, "merged", ""), idle, (2.0, 0.0)),
        ):
            with self.subTest(name):
                found = rows([*weeks(1, 1), *log])
                self.assertEqual([(found["cost", 1][side], found["cost", 2][side]) for side in ("now", "before")], [this, before])

    def test_the_same_cost_in_both_weeks_is_not_worse_when_only_one_was_built_ahead(self):
        late = [e for n in range(12) for e in (spent(MONDAY - 8 * DAY, f"8{n}", 11.0), ev(MONDAY - 7 * DAY + n, "merged", f"8{n}"))]
        found = rows([*weeks(0, 12, before_usd=11.0), *late])["cost", 1]
        self.assertEqual((found["now"], found["before"], found["state"]), (11.0, 11.0, "not worse"))


class Tick(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store, self.now = Store(Path(tmp.name)), NOW
        self.engine = mock.Mock(store=self.store)
        self.engine.clock.side_effect = lambda: self.now
        self.path = self.store.root / "events.jsonl"

    def write(self, log):
        self.path.write_text("".join(json.dumps(e) + "\n" for e in log), encoding="utf-8")

    def tick(self):
        """What one tick logged."""
        before = len(self.store.history())
        week_figures.tick_last(self.engine, {}, self.store.root)
        return self.store.history()[before:]

    def test_one_set_a_utc_day_and_none_for_the_days_missed(self):
        self.write(weeks(10, 10))
        first = self.tick()
        self.assertEqual(len(first), len(rows([])))
        self.now = MONDAY + DAY - 1
        self.assertEqual(self.tick(), [])
        self.now += 1
        self.assertEqual(len(self.tick()), len(first))
        self.now += 3 * DAY
        self.assertEqual([len(self.tick()), len(self.tick())], [len(first), 0])

    def test_ticks_at_any_times_log_one_whole_set_on_each_utc_day_with_a_tick(self):
        dice, whole = random.Random(1201), list(rows([]))
        for _ in range(30):
            self.write(weeks(2, 2))
            (self.store.root / week_figures.STATE).unlink(missing_ok=True)
            times = sorted(MONDAY + dice.randrange(6) * DAY + dice.choice((0, 1, DAY - 1, dice.randrange(DAY))) for _ in range(dice.randint(1, 25)))
            logged = {at // DAY: [] for at in times}
            for self.now in times:
                logged[self.now // DAY] += [(e["question"], e["row"]) for e in self.tick()]
            self.assertEqual(logged, dict.fromkeys(logged, whole), times)

    def test_a_tick_beside_another_at_it_logs_no_second_set(self):
        self.write(weeks(1, 1))
        with (self.store.root / week_figures.LOCK).open("a") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            self.assertEqual(self.tick(), [])
        self.assertTrue(self.tick())

    def test_a_tick_killed_halfway_logs_the_whole_set_again(self):
        self.write(weeks(1, 1))
        left = [self.store.note]
        with mock.patch.object(self.store, "note", lambda *args, **fields: left.pop()(*args, **fields)), self.assertRaises(IndexError):
            self.tick()
        self.assertEqual(sum(e["type"] == "week_figure" for e in self.store.history()), 1)
        self.assertEqual([(e["question"], e["row"]) for e in self.tick()], list(rows([])))

    def test_an_empty_or_missing_log_logs_nothing(self):
        self.assertEqual(self.tick(), [])
        self.write([])
        self.assertEqual(self.tick(), [])
        self.write(weeks(1, 0))
        self.assertTrue(self.tick())  # the same day, once there is something to count

    def test_each_trial_gets_its_verdict_and_the_warning_to_read_it_stays(self):
        other = [e | ({"step": "ai-review"} if e.get("step") == "build" else {}) for e in run("9", "main", on=old("main"))]
        log = [*arms({}, {}, count=3), *run("8", "main", on=old("main")), *other]
        self.write(log)
        pipelines = [{"steps": [{"id": "build", "trial": {"runs": 2}}]}]
        logged = self.tick()
        self.assertEqual(sorted(e["trial_name"].partition(" ")[2] for e in logged if e["type"] == "trial_verdict")[-1], "no hash")
        self.assertEqual({e["type"] for e in logged}, {"week_figure", "trial_verdict"})
        self.assertTrue(trial.overdue(pipelines, log))
        self.assertEqual(trial.overdue(pipelines, self.store.history()), trial.overdue(pipelines, log))

    def test_stats_json_has_the_rows_of_the_event_and_no_words_of_a_stop_are_sent(self):
        self.write([*weeks(12, 11, 2.0), ev(MONDAY - DAY, "stop", "7000", reason=WORDS, reason_code="question")])
        logged, out = self.tick(), io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": f"{tmp}/config.toml", "XDG_STATE_HOME": tmp}), cli_patch("Engine", return_value=self.engine), mock.patch("workshop.features.stats.time.time", return_value=NOW), contextlib.redirect_stdout(out):
            Path(tmp, "config.toml").write_text("[repos]\n", encoding="utf-8")
            self.assertEqual(main(["stats", "--json"]), 0)
        fields = event_table.table()["week_figure"].required
        self.assertEqual(json.loads(out.getvalue())["week_figures"], [{name: e[name] for name in fields} for e in logged])
        sent = [{one["key"] for one in otel.record(e, event_table.table(), 0)["attributes"]} for e in logged]
        self.assertLessEqual({"question", "row", "figure", "now", "before", "state"}, sent[0])
        self.assertNotIn(WORDS, json.dumps(logged))


if __name__ == "__main__":
    unittest.main()
