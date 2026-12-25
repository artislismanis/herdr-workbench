import isolation  # noqa: F401
import contextlib
import io
import json
import os
import random
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop import events as event_table  # noqa: E402
from workshop.__main__ import main  # noqa: E402
from workshop.features import otel, trial, verdict  # noqa: E402
from workshop.store import Store  # noqa: E402
from cli_patch import cli_patch  # noqa: E402

SETTINGS = {"model": "opus", "effort": "medium", "share": 50}
STEP = {"id": "implement", "model": "sonnet", "effort": "high"}


def ev(kind, key, **fields):
    return {"at": "2026-12-10T00:00:00Z", "type": kind, "repo": "alpha", "key": key, **fields}


def drawn(arm, settings=SETTINGS):
    """What a run logs on each step event, from the draw itself."""
    with mock.patch.object(trial.scoring.RNG, "random", return_value={"trial": 0.0, "main": 0.999}[arm]):
        return trial.draw(STEP | {"trial": settings})


def old(arm):
    """What a run logged before a trial had a hash."""
    return {"arm": arm, "model": {"main": "sonnet", "trial": "opus"}[arm], "share": 50}


def run(key, arm, usd=10.0, bugs=0, red=0, checked=True, ended=True, rounds=1, on=None):
    """One run: its build, the red CI rounds, its PR and the second check of it."""
    on, pr = on or drawn(arm), f"https://github.com/o/r/pull/{key}"
    found = [ev("claimed", key)]
    for n in range(rounds):
        found += [ev("step", key, step="implement", state="running", **on), ev("spent", key, step="implement", usd=None if usd is None else usd / rounds, minutes=2.0, tokens_in=1, tokens_out=1), ev("step", key, step="implement", state="done", verdict="", **on)]
    found += [ev("step", key, step="open-pr", state="done", pr=pr), *(ev("step", key, step="ci", state="done", verdict="FAILED") for _ in range(red))]
    if ended:
        found.append(ev("finished", key, pr=pr))
    if checked:
        found.append(ev("independent_verdict", f"rev-{key}", verdict="PASS", blocking=[f"F{n}" for n in range(bugs)], head="h"))
    return found


def arms(main, other, count=20, **more):
    """`count` runs in each arm. A figure that is a function takes the number of the run."""
    log = []
    for n in range(count):
        for arm, how in (("main", main), ("trial", other)):
            log += run(f"{n + 1}{'0' if arm == 'main' else '1'}", arm, **{name: value(n) if callable(value) else value for name, value in (more | how).items()})
    return log


def around(usd):
    return lambda n: usd + n % 5 - 2  # a spread of 2 either way


def judged(log):
    one, = verdict.trials(log)
    return one


class Verdicts(unittest.TestCase):
    def test_a_known_winner_is_named(self):
        dear, cheap = {"usd": around(12)}, {"usd": around(6)}
        for name, log, wanted in (
            ("the trial is cheaper", arms(dear, cheap), "keep the trial"),
            ("it is dearer", arms(cheap, dear), "keep main"),
            ("it is cheaper with more later bugs", arms(dear, cheap | {"bugs": lambda n: 2 + n % 2}), "keep main"),
            ("it is cheaper with more red CI", arms(dear, cheap | {"red": 1}), "keep main"),
        ):
            with self.subTest(name):
                one = judged(log)
                self.assertEqual((one["verdict"], one["runs_to_come"], one["main_runs"], one["trial_runs"]), (wanted, 0, 20, 20))

    def test_equal_arms_have_no_winner(self):
        for name, log, wanted in (("the same each run", arms({}, {}), "no difference"), ("a small spread", arms({"usd": around(12)}, {"usd": around(12)}), "no difference"), ("a wide spread", arms({"usd": lambda n: 1 + n * n}, {"usd": lambda n: 1 + n * n}), "too early")):
            with self.subTest(name):
                one = judged(log)
                self.assertEqual((one["verdict"], one["gap"]), (wanted, 0))
                self.assertEqual(one["runs_to_come"] > 0, wanted == "too early")

    def test_a_guard_with_a_worse_mean_blocks_a_win_until_its_range_is_clear(self):
        one = judged(arms({"usd": around(12), "bugs": lambda n: n % 2}, {"usd": around(6), "bugs": lambda n: n % 2 + (n % 5 == 0)}))
        self.assertLess(one["figures"]["later_bugs"]["low"], 0)
        self.assertEqual(one["verdict"], "too early")
        self.assertGreater(one["runs_to_come"], 0)

    def test_the_range_is_a_normal_95_percent_one(self):
        one = judged(arms({"usd": around(12)}, {"usd": around(6)}))
        half = 1.96 * (2 * (40 / 19) / 20) ** 0.5  # each arm: 20 runs, squares that add up to 40
        self.assertAlmostEqual(one["low"], -6 - half, places=3)
        self.assertAlmostEqual(one["high"], -6 + half, places=3)

    def test_a_thin_arm_is_too_early_and_says_about_how_many_runs_it_needs(self):
        cheaper = [{"usd": 12.0}, {"usd": 6.0}]
        for name, log, runs, more in (
            ("nine runs in each", arms(*cheaper, count=9), (9, 9), 2),
            ("one arm alone", [e for n in range(12) for e in run(f"{n + 1}", "main")], (12, 0), 20),
            ("no ended run", arms(*cheaper, ended=False), (0, 0), 20),
            ("no checked PR", arms(*cheaper, checked=False), (20, 20), 20),
            ("no checked PR on one arm", arms(cheaper[0], cheaper[1] | {"checked": False}), (20, 20), 20),
            ("half the PRs checked", arms(*cheaper, count=16, checked=lambda n: n % 2 == 0), (16, 16), 8),
        ):
            with self.subTest(name):
                one = judged(log)
                self.assertEqual((one["verdict"], (one["main_runs"], one["trial_runs"]), one["runs_to_come"]), ("too early", runs, more))
                self.assertIn(f"Verdict: too early, about {more} more runs to come", verdict.render([one]))

    def test_a_guard_that_no_run_has_a_value_for_holds_the_verdict_until_guards_leaves_it_out(self):
        dear, cheap, said = {"usd": around(100)}, {"usd": around(10)}, "No ended run has a value for later bugs a checked PR. If none ever will, leave `later_bugs` out of `guards`"
        left_out = run("999", "main", ended=False, on=drawn("main", SETTINGS | {"guards": ["ci_failures"]}))
        for name, log, wanted in (
            ("a dearer trial", arms(cheap, dear, checked=False), "keep main"),
            ("a cheaper one", arms(dear, cheap, checked=False), "keep the trial"),
            ("a cheaper one with more red CI", arms(dear, cheap | {"red": 1}, checked=False), "keep main"),
        ):
            with self.subTest(name):
                one = judged(log)
                self.assertEqual((one["verdict"], one["guards"], one["no_value"]), ("too early", ["later_bugs", "ci_failures"], ["later_bugs"]))
                self.assertIn(said, verdict.render([one]))
                one = judged(log + left_out)
                self.assertEqual((one["verdict"], one["main_runs"], one["trial_runs"], one["guards"], one["no_value"]), (wanted, 20, 20, ["ci_failures"], []))
                self.assertNotIn("No ended run has", verdict.render([one]))
        for name, log in (("every PR checked", arms(dear, cheap)), ("one arm checked", arms(dear, cheap | {"checked": False})), ("no ended run", arms(dear, cheap, ended=False, checked=False))):
            with self.subTest(name):
                one = judged(log)
                self.assertEqual((one["guards"], one["no_value"]), (["later_bugs", "ci_failures"], []))
                self.assertNotIn("No ended run has", verdict.render([one]))

    def test_a_small_share_takes_more_runs_to_fill_its_arm(self):
        log = [e for n in range(9) for arm in ("main", "trial") for e in run(f"{n + 1}{int(arm == 'trial')}", arm, on=drawn(arm, SETTINGS | {"share": 20}))]
        self.assertEqual(judged(log)["runs_to_come"], 5)

    def test_the_runs_still_to_come_settle_it_where_the_gap_stays(self):
        spread = {"usd": lambda n: n % 5 * 10}
        more = judged(arms(spread, spread))["runs_to_come"]
        self.assertEqual([judged(arms(spread, spread, count=20 + n))["verdict"] for n in (more // 4, more // 2 + 5)], ["too early", "no difference"])

    def test_an_unpriced_run_is_left_out_of_the_cost_and_said(self):
        one = judged(arms({"usd": 12.0}, {"usd": lambda n: None if n < 3 else 6.0}))
        cost = one["figures"]["cost"]
        self.assertEqual((cost["trial"], cost["trial_n"], one["trial_runs"], one["no_price"]), (6.0, 17, 20, 3))
        self.assertIn("3 runs left out of the cost", verdict.render([one]))

    def test_the_line_of_the_newest_run_decides(self):
        log = arms({"usd": 12.0, "rounds": 1}, {"usd": 6.0, "rounds": 3})
        self.assertEqual(judged(log)["verdict"], "keep the trial")
        newest = run("999", "main", ended=False, on=drawn("main", SETTINGS | {"share": 20, "runs": 5, "decides": "rounds", "guards": ["stops"]}))
        one = judged(log + newest)
        self.assertEqual((one["verdict"], one["decides"], one["guards"], one["gap"]), ("keep main", "rounds", ["stops"], 2))

    def test_a_run_that_changed_arm_counts_in_neither(self):
        log = [*run("1", "main"), *run("2", "trial")]
        moved = [ev("claimed", "3"), ev("step", "3", step="implement", state="running", **drawn("trial")), ev("step", "3", step="implement", state="running", **drawn("main")), ev("finished", "3", pr="")]
        one = judged(log + moved)
        self.assertEqual((one["main_runs"], one["trial_runs"], one["moved"]), (1, 1, 1))


class Trials(unittest.TestCase):
    def test_older_runs_join_the_trial_that_names_no_effort(self):
        plain = {"model": "opus", "share": 50}
        before = [e for n in range(10) for arm in ("main", "trial") for e in run(f"{n + 1}{int(arm == 'trial')}", arm, on=old(arm))]
        self.assertEqual([(one["trial"], one["main_runs"], one["decides"]) for one in verdict.trials(before)], [("", 10, "cost")])
        same, climbing = run("900", "trial", on=drawn("trial", plain)), run("901", "trial")
        found = {one["trial"]: (one["main_runs"], one["trial_runs"]) for one in verdict.trials([*before, *same, *climbing])}
        self.assertEqual(found, {trial.trial_id(plain): (10, 11), trial.trial_id(SETTINGS): (0, 1)})
        other = run("902", "trial", on=drawn("trial", {"model": "fable", "share": 50}))
        self.assertEqual(sorted(one["trial_runs"] for one in verdict.trials([*before, *other])), [1, 10])
        later = run("903", "trial", on=drawn("trial", plain | {"later": True}))
        self.assertEqual(sorted(one["trial_runs"] for one in verdict.trials([*before, *later])), [1, 10])
        mains = [e for e in before if e["key"].endswith("0")]
        self.assertEqual([(one["main_runs"], one["trial_runs"]) for one in verdict.trials([*mains, *other])], [(10, 1)])

    def test_two_trials_with_no_hash_have_a_name_each_and_the_newest_run_ranks_first(self):
        other = [e | ({"step": "ai-review"} if e.get("step") == "implement" else {}) for e in run("2", "main", on=old("main"))]
        found = {one["trial_name"]: one["rank"] for one in map(verdict.logged, verdict.trials([*run("1", "main", on=old("main")), *other]))}
        self.assertEqual(found, {"implement, no hash": 2, "ai-review, no hash": 1})

    def test_what_makes_a_new_trial(self):
        base = {"model": "opus", "effort": "low", "prompt": "a.md", "again": "b.md", "share": 50}
        for key, new, differs in (("model", "fable", True), ("effort", "high", True), ("prompt", "c.md", True), ("again", "c.md", True), ("later", True, True), ("later", False, False), ("share", 10, False), ("runs", 9, False), ("decides", "stops", False), ("guards", [], False)):
            with self.subTest(key=key, new=new):
                self.assertEqual(trial.trial_id(base | {key: new}) != trial.trial_id(base), differs)


def judged_before(one):
    """`_judged` as it was with only the figures that decide or guard, kept here to compare with."""
    decides, guards = one.line.get("decides", trial.DECIDES), list(one.line.get("guards", trial.GUARDS))
    figures = {name: verdict._gap(one.values["main"][name], one.values["trial"][name]) for name in dict.fromkeys([decides, *guards, *trial.GUARDS])}
    said, more = verdict._verdict(one, figures, decides, guards)
    return {"step": one.step, "trial": one.id, "verdict": said, "decides": decides, **{key: figures[decides][key] for key in ("gap", "low", "high")}, "runs_to_come": more}


class AlwaysHolds(unittest.TestCase):
    def logs(self, count):
        """Made-up logs with runs of up to four trials of a step mixed together, and the trial each run is in."""
        dice = random.Random(1202)
        for _ in range(count):
            ways = [{"share": dice.randint(1, 99), **{key: dice.choice(words) for key, words in (("model", ("opus", "fable")), ("effort", ("low", "high")), ("prompt", ("a.md", "b.md")), ("later", (True, False))) if dice.random() < 0.6}, "decides": dice.choice(("cost", "minutes", "rounds", "stops", "later_bugs", "ci_failures"))} for _ in range(4)]
            log, home = [], {}
            for n in range(dice.randint(0, 120)):
                settings, arm = dice.choice(ways), dice.choice(("main", "trial"))
                ended = dice.random() < 0.9
                log += run(str(n + 1), arm, usd=dice.choice((None, dice.uniform(0, 30), 5.0)), bugs=dice.randint(0, 2), red=dice.randint(0, 1), checked=dice.random() < 0.8, ended=ended, rounds=dice.randint(1, 3), on=drawn(arm, settings))
                home[str(n + 1)] = (trial.trial_id(settings), arm, ended)
            yield log, home

    def test_the_same_log_gives_the_same_verdict_and_a_print_of_it_changes_nothing(self):
        for log, _ in self.logs(60):
            first = verdict.trials(log)
            printed = [{"at": "2026-12-11T00:00:00Z", "repo": "workshop", "key": "trial", "type": kind, **fields} for kind, fields in [("trial_read", {}), *(("trial_verdict", verdict.logged(one)) for one in first)]]
            self.assertEqual(verdict.trials(json.loads(json.dumps(log))), first)
            self.assertEqual(verdict.trials([*log, *printed]), first)
            self.assertEqual(verdict.render(verdict.trials([*log, *printed])), verdict.render(first))
            for one in first:
                self.assertEqual(one["runs_to_come"] > 0, one["verdict"] == "too early")
                self.assertIsInstance(one["runs_to_come"], int)

    def test_the_figures_for_the_page_change_no_verdict(self):
        for log, _ in self.logs(60):
            with mock.patch.object(verdict, "_judged", judged_before):
                before = verdict.trials(log)
            self.assertEqual([{key: new[key] for key in old} for new, old in zip(verdict.trials(log), before, strict=True)], before)

    def test_runs_with_no_hash_join_only_a_trial_of_their_model_and_none_is_lost(self):
        joined = 0
        for n, (log, home) in enumerate(self.logs(200)):
            older = [("main",), ("main", "trial")][n % 2] * 3
            log = [e for number, arm in enumerate(older, 1000) for e in run(str(number), arm, on=old(arm))] + log
            own = {name: tuple(list(home.values()).count((name, arm, True)) for arm in ("main", "trial")) for name in {name for name, _, _ in home.values()}}
            lines = {e["trial"]: e for e in log if e.get("trial") and e["arm"] == "trial"}
            found = {one["trial"]: (one["main_runs"], one["trial_runs"]) for one in verdict.trials(log)}
            grown = [name for name in found if found[name] != own.get(name)]
            self.assertEqual(len(grown), 1)
            self.assertEqual(found[grown[0]], tuple(own.get(grown[0], (0, 0))[at] + older.count(arm) for at, arm in enumerate(("main", "trial"))))
            if grown[0] and "trial" in older:
                joined += 1
                self.assertEqual((lines[grown[0]]["model"], lines[grown[0]].keys() & {"effort", "later"}), ("opus", set()))
        self.assertGreater(joined, 0)

    def test_each_run_counts_in_its_own_trial_and_no_other(self):
        for log, home in self.logs(60):
            ran = {name for name, _, _ in home.values()}
            found = {one["trial"]: (one["main_runs"], one["trial_runs"]) for one in verdict.trials(log)}
            self.assertEqual(found, {name: tuple(list(home.values()).count((name, arm, True)) for arm in ("main", "trial")) for name in ran})


class Printed(unittest.TestCase):
    def printed(self, store, *args):
        out, engine = io.StringIO(), mock.Mock(store=store)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": f"{tmp}/config.toml", "XDG_STATE_HOME": tmp}), cli_patch("Engine", return_value=engine), contextlib.redirect_stdout(out):
            Path(tmp, "config.toml").write_text("[repos]\n", encoding="utf-8")
            self.assertEqual(main(["stats", "--by-arm", *args]), 0)
        return out.getvalue()

    def test_each_print_logs_a_verdict_a_trial_that_reaches_telemetry(self):
        log = arms({"usd": around(12)}, {"usd": around(6)}) + run("777", "trial", on=drawn("trial", {"effort": "low", "share": 50}))
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in log), encoding="utf-8")
            store = Store(Path(tmp))
            text = self.printed(store)
            self.assertEqual(self.printed(store), text)
            found = json.loads(self.printed(store, "--json"))
            lines = [e for e in store.history() if e["type"] == "trial_verdict"]
        self.assertEqual(found["arms"], trial.rows(log))
        self.assertEqual(len(lines), 6)
        fields = event_table.table()["trial_verdict"].required
        self.assertEqual([{name: e[name] for name in fields} for e in lines[-2:]], [{name: one[name] for name in fields} for one in found["trials"]])
        sent = {one["key"] for one in otel.record(lines[0], event_table.table(), 0)["attributes"]}
        self.assertLessEqual({"step", "trial", "verdict", "decides", "gap", "low", "high", "main_runs", "trial_runs", "runs_to_come"}, sent)
        table = text.partition("Trial on implement")[2].splitlines()
        self.assertIn("main on sonnet at high, trial on opus at medium", table[0])
        for name in verdict.PAIRED:  # the event, the JSON and the print agree on both arms
            row = next(row for row in table if row.strip().startswith(verdict.SAID[name]))
            for arm in ("main", "trial"):
                value = found["trials"][0]["figures"][name][arm]
                self.assertEqual(lines[0][f"{arm}_{name}"], value)
                self.assertIn(f"{verdict._said(name, value)} from 20", row)
                self.assertIn(f"{arm}_{name}", sent)
        for row, said in zip(table[1:8], ("main (20 runs)  trial (20 runs)  gap     likely range", "$12.00 from 20  $6.00 from 20    -$6.00  -$6.90 to -$5.10", "0.00 from 20", "0.00 from 20", "2.00 from 20", "1.00 from 20", "Verdict: keep the trial"), strict=True):
            self.assertIn(said, row)


if __name__ == "__main__":
    unittest.main()
