import isolation  # noqa: F401
import itertools
import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case  # noqa: E402

from workshop import scoring  # noqa: E402
from workshop.boardview import drill, moved_at  # noqa: E402
from workshop.cost import figures, total  # noqa: E402
from workshop.doctor import Result, doctor  # noqa: E402
from workshop.engine import RETRY_AFTER  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.stats import stats, stats_data  # noqa: E402
from workshop.tick import timed_tick  # noqa: E402
from workshop.tools import Tools, UsageLimit  # noqa: E402

LABELS = {"good": 1.0, "fair": 0.5, "poor": 0.0}


def setUpModule():
    """No test asks GitHub for a newer workshop."""
    looked = mock.patch("workshop.updates.missing", return_value=[])
    looked.start()
    unittest.addModuleCleanup(looked.stop)


def spent(model, usd=0.2):
    return {"model": model, "usd": usd, "turns": 1, "tokens_in": 10, "tokens_out": 5, "minutes": 0.1}


class Scoring(Case):
    def setUp(self):
        super().setUp()
        self.scorer = {"name": "quality", "labels": dict(LABELS), "pass_mark": 0.5, "sampling": 100}
        self.cfg = {"repos": {"repo": {"path": str(self.root)}}, "scorers": [self.scorer]}
        scoring.RNG.seed(430)

    def delivered(self):
        """A run whose first handover is logged, with what a scorer reads."""
        run = self.start()
        (self.kept() / "brief.md").write_text("# DE-1: Do the thing", encoding="utf-8")
        (self.kept() / "implement.md").write_text("I built the thing.", encoding="utf-8")
        self.engine.store.event(run, "step", step="implement", state="done")
        self.engine.store.event(run, "spent", step="implement", **spent("claude-opus-5-5"))
        self.engine.store.event(run, "finished", pr="https://pr", head="h1", fork="f1")
        return run

    def score(self):
        scoring.score(self.engine, self.cfg, self.root)

    def logged(self, kind):
        return [e for e in self.engine.store.history() if e["type"] == kind]

    def run_file(self):
        return self.engine.store.path("repo", "DE-1").read_bytes()

    def test_sampling_picks_about_the_set_share_and_decides_once(self):
        self.scorer["sampling"] = 20
        for n in range(2000):
            self.engine.store.note("repo", f"DE-{n}", "finished", pr="p", head="h", fork="f")
        found, _ = scoring.scorers(self.cfg)
        first = scoring.pick(self.engine, self.cfg, found)
        decided = self.engine.store.read(scoring.SCORES)["seen"]
        sampled = len(first) + sum(due == 0 for due in decided.values())
        self.assertAlmostEqual(sampled / 2000, 0.2, delta=0.03)
        second = scoring.pick(self.engine, self.cfg, found)
        after = self.engine.store.read(scoring.SCORES)["seen"]
        self.assertFalse({ident for ident, _, _ in first} & {ident for ident, _, _ in second})
        self.assertEqual(sampled, len(first) + len(second) + sum(due == 0 for due in after.values()))

    def test_a_tick_takes_no_more_than_its_share(self):
        for n in range(5):
            self.engine.store.note("repo", f"DE-{n}", "finished", pr="p", head="h", fork="f")
        self.assertEqual(len(scoring.pick(self.engine, self.cfg, scoring.scorers(self.cfg)[0])), scoring.PER_TICK)

    def test_a_score_is_recorded_once_and_shown_in_stats(self):
        self.delivered()
        self.tools.replies = ["good\n"]
        self.score()
        self.score()
        (call,) = self.tools.asked
        self.assertEqual((call["model"], call["tools"], call["max_usd"], call["add_dirs"]), ("claude-haiku-5-5", ["Read", "Grep", "Glob"], 0.5, [self.kept()]))
        self.assertEqual(call["tags"], {"repo": "repo", "ticket": "DE-1", "step": "score"})
        for given in ("# DE-1: Do the thing", "I built the thing.", "diff f1 h1", "Changed behaviour has a test", "- poor"):
            self.assertIn(given, call["prompt"])
        (event,) = self.logged("scored")
        week = event["week"]
        self.assertRegex(week, r"^\d{4}-W\d\d$")
        self.assertEqual({k: event[k] for k in ("scorer", "target", "label", "score", "passed", "step_model")}, {"scorer": "quality", "target": "run", "label": "good", "score": 1.0, "passed": True, "step_model": "claude-opus-5-5"})
        row = {"scored": 1, "passed": 1, "pass_share": 1.0, "mean_score": 1.0}
        self.assertEqual(stats_data(self.engine.store.history())["scores"], {"quality": {"by_repo": {"repo": row}, "by_model": {"claude-opus-5-5": row}, "by_week": {week: row}}})
        text = stats(self.engine.store.history())
        for name, key in (("by repo", "repo"), ("by step model", "claude-opus-5-5"), ("by week", week)):
            self.assertIn(f"Scores from quality {name}:\n  {key}: 1 scored, 1 passed (100%), mean score 1.00", text)

    def test_a_label_under_the_pass_mark_fails(self):
        self.delivered()
        self.tools.replies = ["poor"]
        self.score()
        self.assertFalse(self.logged("scored")[0]["passed"])

    def test_a_grade_moves_no_figure_of_the_run(self):
        run = self.delivered()
        before, age, budget = stats_data(self.engine.store.history()), moved_at(self.engine.store.history()), total(self.engine.store.events(run))
        self.tools.replies = ["good"]
        with mock.patch("workshop.store.now", return_value="2099-01-01T00:00:00Z"):
            self.score()
        after = stats_data(self.engine.store.history())
        for key in ("tickets_finished", "first_pass", "first_pass_machine", "rounds_per_ticket"):
            self.assertEqual(after[key], before[key])
        self.assertEqual((moved_at(self.engine.store.history()), total(self.engine.store.events(run))), (age, budget))
        self.assertEqual(after["by_step"]["score"]["usd"], 0.05)
        events = self.engine.store.events(run)
        self.assertEqual([r["step"] for r in figures(events)["rounds"]], ["implement"])
        shown = "\n".join("".join(span.text for span in line.spans) for line in drill(run, events, "t", "", "", 120))
        self.assertIn("$0.20", shown)
        self.assertNotIn("$0.25", shown)
        self.assertNotIn("scored", shown.split("Log")[-1])
        self.assertNotIn("scored", [e["type"] for e in self.engine.facts(run)["events"]])
        split = stats(self.engine.store.history()).split("Cost split by step, finished tickets:\n")[1]
        steps = [line.split(":")[0].strip() for line in itertools.takewhile(lambda line: line.startswith("  "), split.splitlines())]
        self.assertEqual(steps, ["implement"])

    def test_a_grade_alone_makes_no_ticket_one_to_measure(self):
        self.engine.store.note("repo", "DE-9", "finished", pr="p", head="h", fork="f")
        self.engine.store.note("repo", "DE-9", "spent", step="score", check=True, scorer="quality", **spent("claude-haiku-5-5"))
        self.assertEqual(stats_data(self.engine.store.history())["tickets_finished"], 0)

    def test_an_error_records_no_score_leaves_the_run_and_isnt_tried_again(self):
        cases = (("the call fails", ToolError("claude failed: boom"), "boom", 0.5), ("an unknown label", "excellent", "isn't one of the labels", 0.5), ("the cap is reached", "good", "cost cap", 0.05))
        self.delivered()
        for name, reply, said, cap in cases:
            with self.subTest(name):
                (self.engine.store.root / scoring.SCORES).unlink(missing_ok=True)
                self.scorer["max_usd"], self.tools.replies, self.tools.asked = cap, [reply], []
                before = self.run_file()
                self.score()
                self.score()
                self.assertEqual((len(self.tools.asked), self.logged("scored"), self.run_file()), (1, [], before))
                self.assertIn(said, self.logged("check_failed")[-1]["reason"])

    def test_a_diff_that_cant_be_built_is_an_error(self):
        self.delivered()
        with mock.patch.object(self.tools, "patch", side_effect=ToolError("git diff failed: bad object")):
            self.score()
        self.assertEqual(self.tools.asked, [])
        self.assertIn("bad object", self.logged("check_failed")[0]["reason"])

    def test_the_usage_limit_puts_it_off_until_the_reset(self):
        self.delivered()
        self.tools.replies = [UsageLimit("claude failed: limit", self.now + 100), "good"]
        self.score()
        self.now += 99
        self.score()
        self.assertEqual((len(self.tools.asked), self.logged("scored")), (1, []))
        self.now += RETRY_AFTER + 1
        self.score()
        self.assertEqual((len(self.tools.asked), len(self.logged("scored"))), (2, 1))

    def test_a_put_off_is_kept_where_the_code_changed_during_the_refused_call(self):
        self.delivered()
        self.tools.replies = [UsageLimit("claude failed: limit", self.now + 100), "good"]
        with mock.patch("workshop.launch.STARTED", "old"), mock.patch("workshop.launch.code_commit", side_effect=["old", "new", "new"]):
            self.score()
        self.assertEqual(list(self.engine.store.read(scoring.SCORES)["seen"].values()), [self.now + 100 + RETRY_AFTER])

    def test_a_hold_leaves_the_run_to_be_graded_once_it_lifts(self):
        self.delivered()
        self.throttle.held, self.tools.replies = "The 5h limit is 95% used.", ["good"]
        self.score()
        self.assertEqual(self.tools.asked, [])
        self.throttle.held = ""
        self.score()
        self.assertEqual(len(self.logged("scored")), 1)

    def test_with_no_scorers_nothing_runs_or_is_kept(self):
        self.delivered()
        self.cfg.pop("scorers")
        events = self.engine.store.history()
        self.score()
        self.assertEqual((self.tools.asked, self.engine.store.history()), ([], events))
        self.assertFalse((self.engine.store.root / scoring.SCORES).exists())

    def test_a_delivery_from_before_the_scorer_isnt_graded(self):
        self.delivered()
        self.now = time.time() + 60  # the first tick with the scorer comes after the handover
        self.score()
        self.assertEqual(self.tools.asked, [])

    def test_a_scorer_taken_out_and_put_back_grades_nothing_from_between(self):
        self.score()
        self.cfg["scorers"] = []
        self.score()
        self.delivered()
        self.cfg["scorers"], self.now = [self.scorer], time.time() + 60
        self.score()
        self.assertEqual(self.tools.asked, [])

    def test_a_step_target_grades_that_steps_report_and_model(self):
        run = self.delivered()
        (self.kept() / "tasks.md").write_text("The task list.", encoding="utf-8")
        self.engine.store.event(run, "step", step="tasks", state="done")
        (self.kept() / "ask.md").write_text("unrelated", encoding="utf-8")
        self.scorer["target"], self.tools.replies = "implement", ["fair"]
        self.score()
        (call,) = self.tools.asked
        self.assertIn("I built the thing.", call["prompt"])
        self.assertNotIn("The task list.", call["prompt"])
        self.assertEqual([(e["target"], e["step_model"]) for e in self.logged("scored")], [("implement", "claude-opus-5-5")])

    def test_a_step_the_run_didnt_have_is_no_error(self):
        self.delivered()
        self.scorer["target"] = "deploy"
        self.score()
        self.assertEqual((self.tools.asked, self.logged("check_failed")), ([], []))

    def test_a_later_round_of_a_report_isnt_graded_in_place_of_the_handed_over_one(self):
        self.delivered()
        report = self.kept() / "implement.md"
        report.rename(self.kept() / "implement-1.md")
        report.write_text("After your rework.", encoding="utf-8")
        os.utime(report, (time.time() + 3600,) * 2)
        self.tools.replies = ["good"]
        self.score()
        self.assertIn("I built the thing.", self.tools.asked[0]["prompt"])
        self.assertNotIn("After your rework.", self.tools.asked[0]["prompt"])

    def test_a_report_a_later_send_back_set_aside_is_still_graded(self):
        self.delivered()
        (self.kept() / "implement.md").rename(self.kept() / "stale-1.implement.md")
        self.tools.replies = ["good"]
        self.score()
        self.assertIn("I built the thing.", self.tools.asked[0]["prompt"])

    def test_a_scorer_with_a_rubric_is_graded_on_it(self):
        rubric = self.root / "rubric.md"
        rubric.write_text("Scope is kept.", encoding="utf-8")
        self.delivered()
        self.scorer["rubric"], self.tools.replies = str(rubric), ["good"]
        self.score()
        self.assertIn("Scope is kept.", self.tools.asked[0]["prompt"])
        self.assertNotIn("Changed behaviour has a test", self.tools.asked[0]["prompt"])

    def test_a_long_diff_is_cut(self):
        self.delivered()
        with mock.patch.object(self.tools, "patch", return_value="x" * 500_000):
            self.score()
        self.assertLess(len(self.tools.asked[0]["prompt"]), 250_000)

    def test_a_bad_scorer_is_named_and_the_others_still_run(self):
        good = {"labels": dict(LABELS), "pass_mark": 0.5}
        bad = {
            "no-pass": good | {"pass_mark": 2},
            "no-fail": good | {"pass_mark": 0},
            "no-labels": {"pass_mark": 0.5},
            "no-mark": {"labels": dict(LABELS)},
            "too-much": good | {"sampling": 101},
            "free": good | {"max_usd": 0},
            "typo": good | {"sample": 5},
            "lost": good | {"rubric": "nowhere.md"},
        }
        self.cfg["scorers"] = [*(one | {"name": name} for name, one in bad.items()), self.scorer, good | {"name": "quality"}, good]
        found, why = scoring.scorers(self.cfg)
        self.assertEqual([s.name for s in found], ["quality"])
        self.assertEqual(set(why), {*bad, "quality", "#11"})
        self.delivered()
        self.tools.replies = ["good"]
        self.score()
        self.assertEqual(len(self.logged("scored")), 1)

    def test_doctor_reports_a_bad_scorer(self):
        cfg = {"repos": {}, "scorers": [{"name": "half", "labels": {"good": 1}, "pass_mark": 0.5}]}
        with mock.patch("workshop.doctor.unresolved", return_value=[]), mock.patch("workshop.doctor._tools", return_value=[]), mock.patch("workshop.doctor.settings_check", return_value=Result("s", True)), mock.patch("workshop.doctor._try", side_effect=lambda name, *a: Result(name, True)), mock.patch("workshop.doctor.models", return_value=[]):
            found = doctor(cfg, launch=False)
        (bad,) = [r for r in found if r.name == "scorer half"]
        self.assertFalse(bad.ok)
        self.assertIn("nothing could fail", bad.detail)

    def test_a_tick_grades_after_its_locked_work(self):
        self.delivered()
        self.tools.replies = ["good"]
        with mock.patch.multiple("workshop.tick", name_check=mock.Mock(return_value=False), read_limits=mock.DEFAULT, warm_tickets=mock.DEFAULT, warm_watched=mock.Mock(return_value={}), look_outcomes=mock.Mock(return_value=[]), consult_lead=mock.Mock(return_value=[]), check_chat=mock.DEFAULT, tick=mock.DEFAULT, poll=mock.DEFAULT, sync_checkouts=mock.DEFAULT):
            timed_tick(self.engine, self.cfg, self.root)
        self.assertEqual(len(self.logged("scored")), 1)


class CostCap(unittest.TestCase):
    def argv(self, **kwargs):
        reply = {"result": "good", "usage": {}, "total_cost_usd": 0.1}
        with mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, json.dumps(reply), "")) as called:
            Tools().claude("p", "m", ["Read"], **kwargs)
        return called.call_args.args[0]

    def test_a_cap_reaches_the_cli_ahead_of_the_tools(self):
        argv = self.argv(max_usd=0.5)
        self.assertEqual(argv[argv.index("--max-budget-usd") + 1], "0.5")
        self.assertLess(argv.index("--max-budget-usd"), argv.index("--allowedTools"))

    def test_without_one_there_is_no_flag(self):
        self.assertNotIn("--max-budget-usd", self.argv())


if __name__ == "__main__":
    unittest.main()
