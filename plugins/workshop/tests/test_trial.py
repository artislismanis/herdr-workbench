import isolation  # noqa: F401
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop.events import logged_as
from workshop import events, profiles, scoring, share  # noqa: E402
from workshop.__main__ import main  # noqa: E402
from workshop.doctor import models, trials  # noqa: E402
from workshop.features import trial  # noqa: E402
from workshop.pipeline import PipelineError, expand, validate  # noqa: E402
from workshop.store import Store  # noqa: E402
from workshop.tools import ToolError, Unanswered  # noqa: E402
from cli_patch import cli_patch  # noqa: E402
from fakes import Case  # noqa: E402

TRIAL = {"model": "sonnet", "share": 30}


def reviewed(**settings):
    step = {"ai-review": {"model": "opus", "trial": TRIAL, **settings}}
    return validate(expand({"steps": ["build", "ai-review"], "step": step}, "mine"))


def drawing(arm):
    return mock.patch.object(scoring.RNG, "random", return_value={"trial": 0.1, "main": 0.9}[arm])


class Loading(unittest.TestCase):
    def test_a_bad_trial_is_refused_with_its_step_named(self):
        for bad in ({"model": "sonnet", "share": 0}, {"model": "sonnet", "share": 100}, {"model": "sonnet", "share": True}, {"share": 30}, {**TRIAL, "speed": "low"}, {**TRIAL, "runs": 0}, "sonnet"):
            with self.subTest(bad=bad), self.assertRaisesRegex(PipelineError, r"mine\.ai-review: trial"):
                reviewed(trial=bad)
        with self.assertRaisesRegex(PipelineError, r"mine\.ai-review: trial needs fresh"):
            reviewed(fresh=False)

    def test_a_profile_cell_can_set_one(self):
        built = profiles.build("M-low", {"step": {"ai-review": {"trial": TRIAL}}})
        self.assertEqual(next(s for s in built["steps"] if s["id"] == "ai-review")["trial"], TRIAL)

    def test_the_draw_splits_by_the_share(self):
        scoring.RNG.seed(846)
        drawn = [trial.draw({"model": "opus", "trial": TRIAL})["arm"] for _ in range(10000)]
        self.assertAlmostEqual(drawn.count("trial") / len(drawn), 0.3, delta=0.02)

    def test_the_step_fields_are_marked_safe_to_send(self):
        step = events.table()["step"]
        self.assertEqual({name for name, one in {**step.required, **step.optional}.items() if one.safe}, {"arm", "model", "share", "effort", "trial", "decides", "guards", "later"})


class Running(Case):
    def setUp(self):
        super().setUp()
        none = str(self.root / "none")
        env = mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": none, "WORKSHOP_REPOS": none, "WORKSHOP_PROMPTS": none})
        env.start()
        self.addCleanup(env.stop)

    def to_review(self, arm, **settings):
        run = self.engine.start("repo", "DE-1", self.root, "main", reviewed(**settings), self.source)
        with drawing(arm):
            return self.finish_agent(run, run.step_agent, "build")

    def kept_model(self, run):
        self.engine._keep(run, run.current, True)
        return self.tools.kept[-1][1]

    def logged(self, step):
        return [{k: e[k] for k in ("arm", "model", "share") if k in e} for e in self.engine.store.history() if e["type"] == "step" and e["step"] == step]

    def test_each_arm_starts_and_resumes_on_its_model(self):
        for arm, model in (("trial", "sonnet"), ("main", "opus")):
            with self.subTest(arm=arm):
                self.setUp()
                run = self.to_review(arm)
                self.assertEqual((self.tools.models[run.step_agent], self.kept_model(run)), (model, model))
                self.finish_agent(run, run.step_agent, "ai-review", "VERDICT: PASS\n")
                self.assertEqual(self.logged("ai-review"), [{"arm": arm, "model": model, "share": 30}] * 2)
                self.assertEqual(set(map(len, self.logged("build"))), {0})

    def test_the_arm_holds_through_a_retry_and_a_rework_round(self):
        run = self.to_review("trial")
        with drawing("main"):
            run = self.park_gone(run)
            self.assertEqual(self.engine.store.history()[-1]["step"], "ai-review")
            run = self.engine.retry(run)
            self.assertEqual(self.tools.models[run.step_agent], "sonnet")
            run = self.finish_agent(run, run.step_agent, "ai-review", "VERDICT: CHANGES_NEEDED\n")
            run = self.finish_agent(run, run.step_agent, "build")
        self.assertEqual((run.current["id"], self.tools.models[run.step_agent]), ("ai-review", "sonnet"))
        self.assertEqual({row["arm"] for row in self.logged("ai-review")}, {"trial"})


    def failing(self, *broken, error="agent_not_ready"):
        real = self.tools.start_agent

        def start(name, pane, files, model="", *args, **kwargs):
            if model in broken and "ai-review" in name:
                self.tools.statuses[name] = "blocked"  # herdr keeps it under its name
                raise ToolError(f"herdr agent failed: {error}")
            real(name, pane, files, model, *args, **kwargs)

        self.tools.start_agent = start

    def figures(self):
        return {row["arm"]: (row["model"], row["runs"], row["failed_starts"]) for row in trial.rows(self.engine.store.history())}

    def test_a_trial_model_that_cant_start_gives_way_to_the_steps_own(self):
        self.failing("sonnet")
        run = self.to_review("trial")
        self.assertEqual((run.stands, self.tools.models[run.step_agent], self.kept_model(run)), ("working", "opus", "opus"))
        self.assertTrue(run.step_agent.endswith("-ai-review-3"))
        run = self.engine.retry(self.park_gone(run))
        self.assertEqual(self.tools.models[run.step_agent], "opus")
        self.finish_agent(run, run.step_agent, "ai-review", "VERDICT: PASS\n")
        self.assertEqual({row["arm"] for row in self.logged("ai-review")}, {"main"})
        self.assertEqual(self.figures(), {"main": ("opus", 1, 0), "trial": ("sonnet", 0, 1)})
        history = self.engine.store.history()
        self.assertIn("  trial sonnet: 0 runs, 1 failed starts", trial.render(trial.rows(history)))
        self.assertEqual([row["failed_starts"] for row in share.build(history, "", "2026-12-22", None, None)["arms"]], [0, 1])

    def test_a_trial_that_fails_at_a_later_round_keeps_the_rounds_it_ran(self):
        run = self.to_review("trial")
        run = self.finish_agent(run, run.step_agent, "ai-review", "VERDICT: CHANGES_NEEDED\n")
        self.failing("sonnet")
        run = self.finish_agent(run, run.step_agent, "build")
        self.finish_agent(run, run.step_agent, "ai-review", "VERDICT: PASS\n")
        rows = {row["arm"]: (row["verdicts"], row["passed"], row["failed_starts"]) for row in trial.rows(self.engine.store.history())}
        self.assertEqual(rows, {"trial": (1, 0, 1), "main": (1, 1, 0)})

    def test_a_one_off_timeout_stays_on_trial_with_no_failed_start(self):
        real, left = self.tools.start_agent, [Unanswered("herdr agent start timed out")]

        def start(name, pane, files, model="", *args, **kwargs):
            if "ai-review" in name and left:
                raise left.pop()
            real(name, pane, files, model, *args, **kwargs)

        self.tools.start_agent = start
        run = self.to_review("trial")
        run = self.engine.advance(self.engine.store.load(run.repo, run.key))
        self.assertEqual((run.stands, run.arms["ai-review"]["arm"], self.tools.models[run.step_agent]), ("working", "trial", "sonnet"))
        self.assertEqual(self.failed_starts(), 0)

    def test_where_the_steps_own_model_cant_start_either_the_run_stops_on_main(self):
        self.failing("sonnet", "opus", error="agent_name_taken")
        run = self.to_review("trial")
        self.assertEqual((run.stands, run.arms["ai-review"]["arm"]), ("stop", "main"))
        self.assertEqual(self.figures()["trial"], ("sonnet", 0, 1))

    def test_a_model_refused_in_the_first_turn_goes_to_main_on_the_next_retry(self):
        for note in ("", "Carry on."):
            with self.subTest(note=note):
                self.setUp()
                run = self.to_review("trial")
                self.tools.refused_model = "There's an issue with the selected model (sonnet)."
                self.tools.api_failed = (self.tools.refused_model, False)  # as it ends the turn
                self.tools.statuses[run.step_agent] = "idle"
                run = self.engine.advance(run)
                self.assertEqual((run.stands, run.arms["ai-review"]["arm"]), ("stop", "trial"))
                self.tools.refused_model = ""
                run = self.engine.retry(run, note)
                self.assertEqual((run.stands, run.arms["ai-review"]["arm"], self.tools.models[run.step_agent]), ("working", "main", "opus"))
                self.assertEqual(self.figures()["trial"], ("sonnet", 1, 1))

    def test_a_retry_to_an_earlier_step_after_a_refused_model_reviews_on_main(self):
        run = self.to_review("trial")
        self.tools.refused_model = "There's an issue with the selected model (sonnet)."
        self.tools.api_failed = (self.tools.refused_model, False)  # as it ends the turn
        self.tools.statuses[run.step_agent] = "idle"
        run = self.engine.advance(run)
        self.tools.refused_model = ""
        run = self.engine.retry(run, to="build")
        run = self.finish_agent(run, run.step_agent, "build")
        self.assertEqual((run.current["id"], run.arms["ai-review"]["arm"], self.tools.models[run.step_agent]), ("ai-review", "main", "opus"))
        self.assertEqual(self.figures()["trial"], ("sonnet", 1, 1))

    def test_a_question_at_the_step_is_logged_against_it(self):
        run = self.to_review("trial")
        (self.kept() / "ask.md").write_text("Ask: Which one?\nWhy now: It shows.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        self.finish_agent(run, run.step_agent, "ai-review")
        self.assertEqual([e.get("step") for e in self.engine.store.history() if e.get("held_as") == "wait"], ["ai-review"])

    def silent(self, pane):
        raise Unanswered("Can't tell whether the pane holds a live agent.")

    def ticks(self, run):
        """Four ticks on a silent herdr, each from the saved run, with a draw that would now pick the other arm."""
        self.tools.pane_agent_active = self.silent
        other = {"trial": "main", "main": "trial"}[run.arms["ai-review"]["arm"]] if "ai-review" in run.arms else "main"
        with drawing(other):
            for _ in range(3):
                self.engine.advance(self.engine.store.load(run.repo, run.key))
        return self.engine.store.load(run.repo, run.key)

    def failed_starts(self):
        return [e["type"] for e in self.engine.store.history()].count("trial_start_failed")

    def test_a_silent_herdr_counts_no_failed_start_and_keeps_the_arm(self):
        for arm in ("trial", "main"):
            with self.subTest(arm=arm):
                self.setUp()
                run = self.engine.start("repo", "DE-1", self.root, "main", reviewed(), self.source)
                answering = self.tools.pane_agent_active
                self.tools.pane_agent_active = self.silent
                with drawing(arm):
                    run = self.finish_agent(run, run.step_agent, "build")
                run = self.ticks(run)
                self.assertEqual((run.arms["ai-review"]["arm"], self.failed_starts()), (arm, 0))
                self.tools.pane_agent_active = answering
                run = self.engine.advance(run)
                self.assertEqual(self.tools.models[run.step_agent], {"trial": "sonnet", "main": "opus"}[arm])

    def test_a_failed_trial_counts_once_while_herdr_is_silent_for_the_main_start(self):
        self.failing("sonnet")
        start, answering = self.tools.start_agent, self.tools.pane_agent_active

        def silent_on_main(name, pane, *args, **kwargs):
            if args[1] == "opus" and "-ai-review-" in name:
                raise Unanswered("herdr gave no answer.")
            return start(name, pane, *args, **kwargs)

        self.tools.start_agent = silent_on_main
        run = self.to_review("trial")
        run = self.ticks(run)
        self.assertEqual((run.arms["ai-review"]["arm"], self.failed_starts()), ("main", 1))
        self.tools.start_agent, self.tools.pane_agent_active = start, answering
        run = self.engine.advance(run)
        self.assertEqual((self.tools.models[run.step_agent], self.failed_starts()), ("opus", 1))

    def test_a_restart_draws_again(self):
        self.to_review("trial")
        run = self.engine.start("repo", "DE-1", self.root, "main", reviewed(), self.source, restart=True)
        with drawing("main"):
            run = self.finish_agent(run, run.step_agent, "build")
        self.assertEqual(run.arms["ai-review"]["arm"], "main")


def ev(kind, key="1", day=10, **fields):
    return {"at": f"2026-12-{day:02d}T00:00:00Z", **logged_as(kind), "repo": "alpha", "key": key, **fields}


def step(state, arm="", key="1", verdict="", name="ai-review", **more):
    drawn = {"arm": arm, "model": {"main": "opus", "trial": "sonnet"}[arm], "share": 30} if arm else {}
    return ev("step", key, step=name, state=state, **({"verdict": verdict} if state == "done" else {}), **drawn, **more)


def spent(key="1", usd=1.0, **fields):
    return ev("spent", key, step="ai-review", turns=1, model="claude-opus-5-5", tokens_in=1, tokens_out=1, minutes=2.0, usd=usd, **fields)


LOG = [
    # Before the trial, so in no arm.
    ev("claimed", "0"), step("running", key="0"), spent("0", 50.0), step("done", key="0", verdict="PASS"),
    # On the main arm: sent back once, then skipped as nothing changed.
    ev("claimed"), step("running", "main"), spent(), spent(usd=0.5, check=True), step("done", "main", verdict="CHANGES_NEEDED"),
    step("running", "main"), spent(), step("done", "main", verdict="PASS"), ev("review_skipped", step="ai-review"), step("done", "main", verdict="PASS"),
    # Restarted onto the trial arm, where it asks, stops and then passes.
    ev("claimed"), step("running", "trial"), spent(usd=0.25), ev("wait", step="ai-review", reason="ai-review asks: which?"), ev("wait", step="ai-review", reason="It needs your approval."),
    ev("stop", step="ai-review", reason="ai-review still says CHANGES_NEEDED after 2 rounds."), spent(usd=None), step("done", "trial", verdict="PASS"),
]


class Figures(unittest.TestCase):
    def test_each_arm_adds_up_its_own_attempts(self):
        both = {"step": "ai-review", "runs": 1}
        self.assertEqual(trial.rows(LOG), [
            {**both, "arm": "main", "model": "opus", "effort": "", "verdicts": 2, "passed": 1, "stops": 0, "failed_starts": 0, "second_checks": 0, "second_check_bugs": 0, "ci_failures": 0, "follow_up_fixes": 0, "pass_rate": 0.5, "rounds": 2, "usd": 2.5, "minutes": 6.0, "unpriced": False},
            {**both, "arm": "trial", "model": "sonnet", "effort": "", "verdicts": 1, "passed": 1, "stops": 2, "failed_starts": 0, "second_checks": 0, "second_check_bugs": 0, "ci_failures": 0, "follow_up_fixes": 0, "pass_rate": 1.0, "rounds": 2, "usd": 0.25, "minutes": 4.0, "unpriced": True},
        ])

    def test_a_stop_that_names_no_step_counts_where_the_run_was(self):
        asks = ev("wait", reason="ai-review asks: which?")
        capped = [step("done", "trial", verdict="CHANGES_NEEDED"), ev("stop", reason="ai-review still says CHANGES_NEEDED after 2 rounds.")]
        log = [ev("claimed"), step("running", "trial"), asks, ev("stop", reason="Agent gone."), *capped]
        self.assertEqual([row["stops"] for row in trial.rows(log)], [3])
        self.assertEqual([row["stops"] for row in trial.rows(log, "2026-12-01")], [3])
        later = ev("stop", reason="The push was refused.")
        for ended in ([step("done", "trial", verdict="PASS")], [step("done", "trial")], [*capped[:1], ev("sent_to", step="build", sender="ai-review", verdict="CHANGES_NEEDED")]):
            with self.subTest(ended=ended):
                self.assertEqual([row["stops"] for row in trial.rows([ev("claimed"), step("running", "trial"), *ended, later])], [0])

    def test_a_round_that_did_its_job_passes_and_a_pr_review_is_not_graded(self):
        for verdict, counts in (("DONE", (1, 1, 1.0)), ("APPROVE", (0, 0, None))):
            with self.subTest(verdict=verdict):
                row = trial.rows([ev("claimed"), step("running", "trial"), step("done", "trial", verdict=verdict)])[0]
                self.assertEqual((row["verdicts"], row["passed"], row["pass_rate"]), counts)

    def test_a_wait_at_a_gate_is_no_stop(self):
        for reason in ("tasks needs your approval.", "The report needs your go: /x/report.md\nTicket: https://example.com/1"):
            with self.subTest(reason=reason):
                log = [ev("claimed"), step("running", "trial"), ev("wait", reason=reason)]
                self.assertEqual([row["stops"] for row in trial.rows(log)], [0])

    def test_a_question_counts_however_it_is_worded(self):
        log = [ev("claimed"), step("running", "trial"), ev("wait", reason="Which file?"), ev("wait", reason="It has spent $9 of its $8 budget.")]
        self.assertEqual([row["stops"] for row in trial.rows(log)], [1])
        self.assertEqual([row["stops"] for row in share.build(log, "", "2026-12-22", None, None)["arms"]], [1])

    def test_stats_by_arm_prints_the_text_or_the_same_figures_as_json_and_logs_the_read(self):
        def printed(*args):
            out, engine = io.StringIO(), mock.Mock()
            engine.store.history.return_value = LOG
            with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": f"{tmp}/config.toml", "XDG_STATE_HOME": tmp}), cli_patch("Engine", return_value=engine), contextlib.redirect_stdout(out):
                Path(tmp, "config.toml").write_text("[repos]\n", encoding="utf-8")
                self.assertEqual(main(["stats", *args]), 0)
            self.assertEqual([call.args for call in engine.store.note.call_args_list], [("workshop", "trial", "trial_read"), ("workshop", "trial", "trial_verdict")])
            return out.getvalue()

        self.assertEqual(json.loads(printed("--by-arm", "--json"))["arms"], trial.rows(LOG))
        self.assertIn("  trial sonnet: 1 runs, pass rate 100% of 1, 2 stops for you, 2 rounds, $0.25 plus unpriced and 4.0 min a run", printed("--by-arm"))


class Doctor(unittest.TestCase):
    def test_it_warns_past_the_number_of_runs_until_a_read(self):
        used = [reviewed(trial={**TRIAL, "runs": 1})]
        log = [ev("claimed"), step("running", "main"), ev("claimed", "2"), step("running", "trial", key="2")]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.jsonl"
            path.write_text("".join(json.dumps(e) + "\n" for e in log), encoding="utf-8")
            for read, warned in ((False, True), (True, False)):
                if read:
                    Store(Path(tmp)).note("workshop", "trial", "trial_read")
                before = path.read_bytes()
                self.assertEqual([(r.name, "workshop stats --by-arm" in r.note) for r in trials(used, path)], [("trial ai-review", True)] if warned else [])
                self.assertEqual(path.read_bytes(), before)

    def test_it_checks_the_trial_model_as_it_does_a_steps(self):
        with mock.patch("workshop.doctor.probe", side_effect=lambda model, steps, token: model):
            found = list(models([reviewed(trial={"model": "fable", "share": 30})], True))
            same = list(models([reviewed(trial={"model": "opus", "share": 30})], False))
        self.assertIn("fable", found)
        notes = {r.name: r.note for r in [*found, *same] if not isinstance(r, str)}
        self.assertIn("measures nothing", notes["trial mine.ai-review"])
