import isolation  # noqa: F401
import copy
import os
import random
import re
import sys
import tomllib
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop import engine_steps, profiles, scoring  # noqa: E402
from workshop.doctor import models  # noqa: E402
from workshop.engine_base import STOPS, Park  # noqa: E402
from workshop.features import ladder, trial  # noqa: E402
from workshop.pipeline import EFFORT, EFFORTS, PipelineError, expand, validate  # noqa: E402
from workshop.store import Run  # noqa: E402
from workshop.tools import ToolError, Unanswered  # noqa: E402
from fakes import Case  # noqa: E402

RUNGS = ["medium", "high", "opus"]
CLIMBING = {"model": "opus", "effort": "medium", "share": 50}
PAGE = Path(trial.__file__).with_suffix(".md")


def drawing(arm):
    return mock.patch.object(scoring.RNG, "random", return_value={"trial": 0.1, "main": 0.9}[arm])


def built(trial_, step="implement", steps=("implement", "ai-review"), **settings):
    table = {"implement": {"model": "sonnet", "effort": "high", "fresh": True}}
    table[step] = table.get(step, {}) | settings | {"trial": trial_}
    return validate(expand({"steps": list(steps), "step": table}, "mine"))


class Loading(unittest.TestCase):
    def test_an_effort_loads_alone_or_with_a_model(self):
        for good in ({"effort": "low", "share": 50}, CLIMBING, {**CLIMBING, "later": True, "decides": "rounds", "guards": ["stops"]}, {**CLIMBING, "guards": []}):
            with self.subTest(good=good):
                self.assertEqual(built(good)["steps"][0]["trial"], good)

    def test_a_wrong_word_is_refused_with_its_step_named(self):
        for key, bad in (("effort", "max"), ("effort", 3), ("later", "yes"), ("decides", "speed"), ("decides", ["cost"]), ("guards", ["speed"]), ("guards", "cost")):
            with self.subTest(key=key, bad=bad), self.assertRaisesRegex(PipelineError, rf"mine\.implement: trial\.{key}"):
                built({**CLIMBING, key: bad})

    def test_each_trial_on_the_page_loads(self):
        section = PAGE.read_text(encoding="utf-8").partition("### Trials of effort to copy\n")[2].partition("\n### ")[0]
        found = re.findall(r"```toml\n(.*?)```", section, re.DOTALL)
        self.assertEqual(len(found), 3)
        for text in found:
            (name, step), = tomllib.loads(text)["step"].items()
            with self.subTest(name):
                self.assertIn("effort", profiles.build("M-low", {"step": {name: step}})["steps"][["tasks", "implement", "qa", "proof", "ai-review"].index(name)]["trial"])

    def test_doctor_warns_only_where_both_arms_run_alike(self):
        for settings, warned in (({"effort": "high"}, True), ({"model": "sonnet"}, True), ({"model": "sonnet[1m]", "effort": "high"}, True), ({"model": "sonnet", "effort": "low"}, False), ({"model": "opus", "effort": "high"}, False), ({"effort": "high", "prompt": "ai-review-light.md"}, False)):
            with self.subTest(settings=settings):
                notes = [found.note for found in models([built({**settings, "share": 50})], False) if found.name == "trial mine.implement"]
                self.assertEqual([("measures nothing" in note) for note in notes], [True] if warned else [])


class Running(Case):
    writes_notes = True

    def setUp(self):
        super().setUp()
        none = str(self.root / "none")
        env = mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": none, "WORKSHOP_REPOS": none, "WORKSHOP_PROMPTS": none})
        env.start()
        self.addCleanup(env.stop)

    def begin(self, arm, trial_=CLIMBING, **settings):
        with drawing(arm):
            return self.engine.start("repo", "DE-1", self.root, "main", built(trial_, **settings), self.source, ladder=RUNGS)

    def on(self, run):
        return self.tools.models[run.step_agent], self.tools.efforts[run.step_agent]

    def build(self, run):
        (self.kept() / "premise.md").write_text(f"PREMISE: cause {len(self.tools.prompts)}\n", encoding="utf-8")  # no diagnostic round
        self.tools.replies = ["DIFFERENT | another cause"]
        return self.finish_agent(run, run.step_agent, "implement")

    def again(self, run):
        """The build ends and the review sends it back."""
        run = self.build(run)
        return self.finish_agent(run, run.step_agent, "ai-review", "VERDICT: CHANGES_NEEDED\n")

    def logged(self, kind, step="implement"):
        return [e for e in self.engine.store.history() if e["type"] == kind and e.get("step") == step]

    def test_each_arm_starts_at_its_effort_climbs_and_resumes_on_its_rung(self):
        for arm, first, second in (("trial", ("opus", "medium"), ("opus", "high")), ("main", ("sonnet", "high"), ("opus", "high"))):
            with self.subTest(arm=arm):
                self.setUp()
                run = self.begin(arm)
                self.assertEqual(self.on(run), first)
                run = self.again(run)
                self.assertEqual(self.on(run), second)
                run = self.engine.store.load(run.repo, run.key)
                self.engine._keep(run, run.current, False)
                self.assertEqual((self.tools.kept[-1][1], self.tools.kept[-1][3]), second)
                self.assertEqual({(e["arm"], e["model"], e["effort"]) for e in self.logged("step")}, {(arm, *first)})
                rows = [row for row in trial.rows(self.engine.store.history()) if row["step"] == "implement"]
                self.assertEqual([(row["arm"], row["model"], row["effort"], row["runs"]) for row in rows], [(arm, *first, 1)])

    def test_a_trial_with_no_effort_climbs_on_neither_arm(self):
        for arm, wanted in (("trial", ("opus", "high")), ("main", ("sonnet", "high"))):
            with self.subTest(arm=arm):
                self.setUp()
                run = self.again(self.begin(arm, {"model": "opus", "share": 50}))
                self.assertEqual((self.on(run), self.logged("stepped_up")), (wanted, []))
                self.assertNotIn("effort", self.logged("step")[-1])

    def test_a_climbed_arm_that_cant_start_goes_to_main_with_no_rung(self):
        run = self.build(self.begin("trial"))
        real = self.tools.start_agent

        def start(name, pane, files, model="", *args, **kwargs):
            if model == "opus" and "-implement-" in name:
                raise ToolError("herdr agent failed: agent_not_ready")
            real(name, pane, files, model, *args, **kwargs)

        self.tools.start_agent = start
        run = self.finish_agent(run, run.step_agent, "ai-review", "VERDICT: CHANGES_NEEDED\n")
        self.assertEqual((run.status, self.on(run), run.arms["implement"]["arm"]), ("running", ("sonnet", "high"), "main"))
        self.assertEqual([(e["model"], e["effort"]) for e in self.logged("trial_start_failed")], [("opus", "medium")])
        self.assertEqual(self.logged("stepped_up"), [])
        rows = {row["arm"]: row["failed_starts"] for row in trial.rows(self.engine.store.history())}
        self.assertEqual(rows, {"main": 0, "trial": 1})
        self.tools.start_agent = real
        self.assertEqual(self.on(self.again(run)), ("opus", "high"))  # from main, one rung up

    def test_an_old_saved_run_resumes_and_climbs_nothing(self):
        run = self.begin("trial", {"model": "opus", "share": 50})
        run.arms["implement"] = {"arm": "trial", "model": "opus", "share": 50}  # as it was saved before a trial had an effort
        self.engine.save(run)
        run = self.again(self.engine.store.load(run.repo, run.key))
        self.assertEqual((self.on(run), self.logged("stepped_up")), (("opus", "high"), []))
        run = self.build(run)
        self.assertEqual(run.current["id"], "ai-review")

    def test_later_holds_the_draw_until_the_second_round(self):
        later = {"model": "sonnet", "effort": "medium", "share": 50, "later": True}
        for arm, wanted in (("trial", ("sonnet", "medium")), ("main", ("opus", "high"))):
            with self.subTest(arm=arm):
                self.setUp()
                with drawing(arm):
                    run = self.engine.start("repo", "DE-1", self.root, "main", built(later, "ai-review", model="opus", effort="high"), self.source)
                    run = self.build(run)
                    self.assertEqual((self.on(run), run.arms), (("opus", "high"), {}))
                    run = self.engine.retry(self.park_gone(run))  # still the first round, as it never ended
                    self.assertEqual((self.on(run), run.arms), (("opus", "high"), {}))
                    self.assertEqual(trial.rows(self.engine.store.history()), [])
                    run = self.finish_agent(run, run.step_agent, "ai-review", "VERDICT: CHANGES_NEEDED\n")
                    run = self.build(run)
                self.assertEqual(self.on(run), wanted)
                self.finish_agent(run, run.step_agent, "ai-review", "VERDICT: PASS\n")
                row, = trial.rows(self.engine.store.history())
                self.assertEqual((row["arm"], row["verdicts"], row["passed"]), (arm, 1, 1))  # the first round is in neither arm

    def test_a_build_drawn_later_starts_its_arm_on_no_rung(self):
        for arm, wanted in (("trial", ("opus", "medium")), ("main", ("sonnet", "medium"))):
            with self.subTest(arm=arm):
                self.setUp()
                run = self.begin(arm, {**CLIMBING, "later": True}, effort="medium")
                with drawing(arm):
                    run = self.engine.retry(self.park_gone(run))
                    self.assertEqual((self.on(run), run.arms), (("sonnet", "high"), {}))
                    run = self.again(run)
                self.assertEqual(self.on(run), wanted)

    def test_the_pr_text_leaves_out_notes_from_before_a_later_draw(self):
        run = Run(repo="r", key="1", repo_path="", base="main", pipeline=built({"prompt": "ai-review-light.md", "again": "ai-re-review-light.md", "share": 50, "later": True}, "ai-review"))
        run.arms["ai-review"], run.loops["ai-review@"] = {"arm": "trial"}, 1
        found = {str(n): {"summary": f"note {n}", "step": "ai-review", "kind": "note", "outcome": "", "round": n} for n in (1, 2)}
        with mock.patch.object(engine_steps.ledger, "load", return_value=found):
            self.assertEqual(self.engine._gaps(run), ["- note 2"])


# Copies of the code a trial with no effort ran on before a trial could name one.


def old_draw(step):
    trial_ = step["trial"]
    arm = "trial" if scoring.RNG.random() * 100 < trial_["share"] else "main"
    return {"arm": arm, "model": (arm == "trial" and trial_.get("model")) or step.get("model", ""), "share": trial_["share"]}


def old_armed(run, step):
    step = step | {key: value for key, value in run.rungs.get(step.get("id", ""), {}).items() if key in ("model", "effort")}
    drawn = run.arms.get(step.get("id", ""), {})
    return step | {"model": drawn["model"]} if drawn.get("arm") == "trial" else step


def old_next(run, step):
    entry = run.rungs.get(step["id"], {})
    model, effort = entry.get("model") or step.get("model", ""), entry.get("effort") or step.get("effort", EFFORT)
    return None if step["id"] in run.arms else ladder.above(run.ladder, model, effort)


def old_leave(engine, run, step, reason):
    drawn = run.arms[step["id"]]
    run.arms[step["id"]] = drawn | {"arm": "main", "model": step.get("model", "")}
    engine.store.event(run, "trial_start_failed", step=step["id"], model=drawn["model"], reason=reason, effort="")


def old_fresh(engine, run, step):
    if "trial" in step and step["id"] not in run.arms and step["id"] not in run.off_trial and not run.cell.endswith("-high"):
        run.arms[step["id"]] = old_draw(step)
    if said := run.model_refused.pop(step["id"], ""):
        old_leave(engine, run, step, said)
    if run.arms.get(step["id"], {}).get("arm") == "trial" and "model" in step.get("trial", {}):
        for _ in range(2):
            try:
                return engine._new_agent(run, step)
            except Unanswered:
                raise
            except (Park, *STOPS) as failed:
                reason = str(failed)
        old_leave(engine, run, step, reason)
    engine._new_agent(run, step)


class Engine(engine_steps.Steps):
    """Records what each start ran on. `ends` says how each one goes: well, failed or with no answer."""

    def __init__(self, armed, ends):
        self.armed, self.ends, self.seen = armed, list(ends), []
        self.store = SimpleNamespace(event=lambda run, kind, **fields: self.seen.append((kind, fields)))

    def save(self, run):
        pass

    def _light_refused(self, run, step):
        return ""

    def _new_agent(self, run, step):
        on = self.armed(run, step)
        self.seen.append((on.get("model"), on.get("effort")))
        if bad := self.ends.pop():
            raise bad("it failed")


class OldAndNewAgree(unittest.TestCase):
    def test_a_trial_with_no_effort_draws_starts_falls_back_and_climbs_as_before(self):
        dice, climbed = random.Random(1202), 0
        for case in range(3000):
            step = {"id": "implement", "fresh": True} | {key: dice.choice(words) for key, words in (("model", ("sonnet", "opus", "")), ("effort", EFFORTS)) if dice.random() < 0.7}
            if dice.random() < 0.8:
                step["trial"] = {"share": dice.choice((1, 30, 99))} | {key: word for key, word in (("model", "opus"), ("prompt", "implement.md")) if dice.random() < 0.7}
            run = Run(repo="r", key="1", repo_path="", base="main", cell=dice.choice(("", "M-low", "M-high")), ladder=dice.choice(([], RUNGS)), pipeline={"steps": [step]})
            if "trial" in step and dice.random() < 0.6:  # drawn by a start before this one
                run.arms["implement"] = old_draw(step)
                if run.arms["implement"]["arm"] == "trial" and dice.random() < 0.3:
                    run.model_refused["implement"] = "refused"
            elif dice.random() < 0.2:
                run.off_trial["implement"] = 1
            if "trial" not in step or "implement" in run.arms or "implement" in run.off_trial:  # a build has a place on the ladder once it has had a prompt
                run.rungs["implement"] = {"given": True, "due": dice.choice(("", "qa"))}
                if "implement" not in run.arms and dice.random() < 0.5:
                    run.rungs["implement"] |= {"effort": "high"}
                self.assertEqual(ladder._next(run, step)[2], old_next(run, step), (case, step, run.arms))
                climbed += old_next(run, step) is not None
            other, seed, ends = copy.deepcopy(run), dice.random(), [dice.choice((None, None, ToolError, Unanswered)) for _ in range(3)]
            seen = []
            for mine, engine, start in ((run, Engine(engine_steps._armed, ends), engine_steps.Steps._fresh_agent), (other, Engine(old_armed, ends), old_fresh)):
                scoring.RNG.seed(seed)
                try:
                    start(engine, mine, step)
                except (ToolError, Unanswered) as failed:
                    engine.seen.append(type(failed))
                arms = {name: {key: drawn.get(key) for key in ("arm", "model", "share")} for name, drawn in mine.arms.items()}
                self.assertFalse(any("effort" in drawn for drawn in mine.arms.values()))
                seen.append((engine.seen, arms, mine.rungs, mine.off_trial, mine.model_refused, mine.loops))
            self.assertEqual(*seen, (case, step))
        self.assertGreater(climbed, 100)


if __name__ == "__main__":
    unittest.main()
