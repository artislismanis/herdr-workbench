import isolation  # noqa: F401
import difflib
import os
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop import profiles, scoring  # noqa: E402
from workshop.doctor import models  # noqa: E402
from workshop.engine_base import RETHINK, RETHINK_OPEN, Park, pr_text  # noqa: E402
from workshop.pipeline import PipelineError, contract_text, expand, load, prompt_text, prompts_of, validate  # noqa: E402
from workshop.tools import ToolError  # noqa: E402
from fakes import Case  # noqa: E402
from test_blocking_lines import rule  # noqa: E402

PAIR = {"prompt": "ai-review-light.md", "again": "ai-re-review-light.md"}
TRIAL = {**PAIR, "share": 50}
# A line only one of the two methods holds, to tell which text an agent was sent.
LIGHT, STRICT = "nothing else", "however rare its input"
WHY = "Reached by: a run.\nCosts: its result.\nCaused by: file.py:1\n"  # without these the light prompts' finding is a note: test_blocking_lines.py


def reviewed(trial=TRIAL, steps=("implement", "ai-review", "pr-text"), **settings):
    step = {"ai-review": {"model": "opus", "trial": trial, **settings}}
    return validate(expand({"steps": list(steps), "step": step}, "mine"))


def renamed():
    pipeline = reviewed()
    next(s for s in pipeline["steps"] if s["id"] == "ai-review")["id"] = "my-review"
    return validate(pipeline)


def drawing(arm):
    return mock.patch.object(scoring.RNG, "random", return_value={"trial": 0.1, "main": 0.9}[arm])


class Loading(unittest.TestCase):
    def test_a_trial_takes_a_prompt_a_model_or_both(self):
        for trial in (TRIAL, {"model": "sonnet", "share": 50}, {**TRIAL, "model": "sonnet"}):
            with self.subTest(trial=trial):
                reviewed(trial)

    def test_a_bad_trial_is_refused_with_its_step_named(self):
        for bad in ({"share": 50}, {"prompt": PAIR["prompt"], "share": 50}, {"again": PAIR["again"], "model": "sonnet", "share": 50}, {**TRIAL, "prompt": "../x.md"}, {**TRIAL, "again": 1}):
            with self.subTest(bad=bad), self.assertRaisesRegex(PipelineError, r"mine\.ai-review: trial"):
                reviewed(bad)

    def test_its_prompts_are_among_those_a_start_looks_for(self):
        self.assertLessEqual(set(PAIR.values()), set(prompts_of(reviewed())))

    def test_doctor_doesnt_say_two_prompts_on_one_model_measure_nothing(self):
        found = list(models([reviewed({**TRIAL, "model": "opus"})], False))
        self.assertNotIn("trial mine.ai-review", [r.name for r in found])


class LightPrompts(unittest.TestCase):
    def test_each_differs_from_its_strict_twin_only_in_the_lines_on_what_blocks(self):
        changed = {
            "ai-review": ("Be sceptical.", "The standards are in", "  - `blocking`:", "  - `needs you`:", "  - `note`:", "- Probe a suspected fault"),
            "ai-re-review": ("Send it back only", "The standards are in", "  - `blocking`:", "  - Raise no new `note`", "- Probe a suspected fault", "- A `blocking` finding still open", "- A `needs you` finding that", "Also write `{run}/notes.json`"),
        }
        for name, starts in changed.items():
            with self.subTest(name=name):
                text = contract_text(f"{name}-light.md")
                self.assertEqual(text.count(rule(text)), 1)
                strict, light = contract_text(f"{name}.md").splitlines(), text.replace(rule(text), "").splitlines()
                self.assertEqual(len(strict), len(light))
                differ = [old for old, new in zip(strict, light) if old != new]
                self.assertEqual(len(differ), len(starts), list(difflib.unified_diff(strict, light, lineterm="")))
                for line, start in zip(differ, starts):
                    self.assertTrue(line.startswith(start), line)

    def test_each_names_what_blocks_and_calls_the_rest_a_note(self):
        for name in PAIR.values():
            with self.subTest(name=name):
                text = contract_text(name)
                for words in ("a done line of the ticket isn't met", "works at the base and breaks with the change", "lost or corrupt data", "a test that tests nothing", "Every other fault is a `note`"):
                    self.assertIn(words, text)
                self.assertNotIn("however rare", text)


class Running(Case):
    writes_notes = True

    def setUp(self):
        super().setUp()
        none = str(self.root / "none")
        env = mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": none, "WORKSHOP_REPOS": none, "WORKSHOP_PROMPTS": none})
        env.start()
        self.addCleanup(env.stop)

    def rate(self, risk):
        self.engine.store.note("repo", "prep-DE-1", "rated", risk=risk, by="you", suggested="")

    def to_review(self, arm, pipeline=None, cell="", risk="low"):
        if risk:
            self.rate(risk)
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline or reviewed(), self.source, cell=cell)
        with drawing(arm):
            return self.finish_agent(run, run.step_agent, "implement")

    def sent(self, run, round_, step="ai-review"):
        return (self.engine.store.files(run) / f"prompt-{step}-{round_}.md").read_text(encoding="utf-8")

    def review(self, run, *findings, step="ai-review"):
        blocks = "".join(f"### {id} {kind}: {summary}\n\nfile.py:1\n{WHY if kind == 'blocking' else ''}\n" for id, kind, summary in findings)
        verdict = "CHANGES_NEEDED" if any(kind == "blocking" for _, kind, _ in findings) else "PASS"
        return self.finish_agent(run, run.step_agent, step, f"## Findings\n\n{blocks}VERDICT: {verdict}\n")

    def fixed(self, run):
        """A build that changes a file `ai-review` reviewed, so it reads again."""
        self.tools.touched_files = ["file.py"]
        run = self.finish_agent(run, run.step_agent, "implement")
        self.tools.touched_files = []
        return run

    def test_each_round_gets_the_prompt_of_its_arm(self):
        for arm, has, lacks in (("trial", LIGHT, STRICT), ("main", STRICT, LIGHT)):
            with self.subTest(arm=arm):
                self.setUp()
                run = self.to_review(arm)
                run = self.review(run, ("F1", "blocking", "it breaks"))
                run = self.finish_agent(run, run.step_agent, "implement")
                self.assertEqual(run.current["id"], "ai-review")
                for round_ in (1, 2):
                    text = self.sent(run, round_)
                    self.assertIn(has, text)
                    self.assertNotIn(lacks, text)
                    self.assertIn("The review pack for this diff", text)
                self.assertIn("Another reviewer sent it back", self.sent(run, 2))

    def test_a_prompt_alone_keeps_the_model_and_a_failed_start_keeps_the_arm(self):
        real = self.tools.start_agent

        def start(name, pane, files, model="", *args, **kwargs):
            if "ai-review" in name:
                raise ToolError("herdr agent failed: agent_not_ready")
            real(name, pane, files, model, *args, **kwargs)

        self.tools.start_agent = start
        run = self.to_review("trial")
        self.assertEqual((run.status, run.arms["ai-review"]["arm"], run.arms["ai-review"]["model"]), ("parked", "trial", "opus"))
        self.assertNotIn("trial_start_failed", [e["type"] for e in self.engine.store.history()])

    def test_a_high_risk_run_never_draws(self):
        for cell in ("S-high", "M-high", "L-high"):
            with self.subTest(cell=cell):
                self.setUp()
                run = self.to_review("trial", cell=cell)
                self.assertEqual(run.arms, {})
                self.assertIn(STRICT, self.sent(run, 1))

    def test_open_notes_reach_the_text_pr_text_is_told_to_carry(self):
        pipeline = reviewed()
        for arm, gaps in (("trial", ["- a slow loop"]), ("main", [])):
            with self.subTest(arm=arm):
                self.setUp()
                run = self.to_review(arm, pipeline)
                run = self.review(run, ("F1", "blocking", "it breaks"), ("F2", "note", "a slow loop"), ("F3", "note", "a vague name"))
                run = self.finish_agent(run, run.step_agent, "implement")
                run = self.finish_agent(run, run.step_agent, "ai-review", "## Findings\n\n## Addressed\n\n- F1 fixed: a\n- F3 fixed: b\n\nVERDICT: PASS\n")
                self.assertEqual(run.current["id"], "pr-text")
                self.assertEqual(self.engine._gaps(run), gaps)
                text = (self.engine.store.files(run) / "prompt-pr-text-1.md").read_text(encoding="utf-8")
                if gaps:
                    self.assertIn("## Known gaps", text)
                    self.assertIn("\n- a slow loop", text)
                    self.assertNotIn("a vague name", text)
                else:
                    self.assertNotIn("Known gaps", text)


    def sent_for(self, run, step):
        return (self.engine.store.files(run) / f"prompt-{step}-1.md").read_text(encoding="utf-8").replace(str(self.engine.store.files(run)), "")

    def test_a_note_closed_after_the_review_passed_is_left_out(self):
        pipeline = reviewed(steps=("implement", "ai-review", "security", "pr-text"), then={"CHANGES_NEEDED": {"goto": "implement", "max": 2}})
        security = next(s for s in pipeline["steps"] if s["id"] == "security")
        security["then"] = {"CHANGES_NEEDED": {"goto": "implement", "max": 2}}
        run = self.to_review("trial", pipeline)
        run = self.review(run, ("F1", "note", "a slow loop"))
        self.assertEqual((run.current["id"], self.engine._gaps(run)), ("security", ["- a slow loop"]))
        run = self.finish_agent(run, run.step_agent, "security", "## Findings\n\n### F1 blocking: a leak\n\nfile.py:1\n\nVERDICT: CHANGES_NEEDED\n")
        run = self.fixed(run)
        run = self.review(run, ("F2", "note", "a vague name"))
        self.assertEqual(self.engine._gaps(run), ["- a slow loop", "- a vague name"])
        run = self.finish_agent(run, run.step_agent, "security", "## Findings\n\n### F2 blocking: a leak\n\nfile.py:2\n\nVERDICT: CHANGES_NEEDED\n")
        run = self.fixed(run)
        self.finish_agent(run, run.step_agent, "ai-review", "## Findings\n\n## Addressed\n\n- F1 fixed: a\n\nVERDICT: PASS\n")
        self.assertEqual(self.engine._gaps(run), ["- a vague name"])

    def test_a_retry_on_the_trial_arm_keeps_the_light_prompt(self):
        run = self.to_review("trial")
        with drawing("main"):
            run = self.engine.retry(self.park_gone(run))
        self.assertEqual(run.current["id"], "ai-review")
        self.assertIn(LIGHT, self.sent(run, 1))

    def test_a_ticket_raised_to_a_high_cell_by_its_floor_draws_no_arm(self):
        cell = profiles.raise_to(profiles.cell_for("S", "low"), "M-high")
        self.assertEqual(self.to_review("trial", cell=cell).arms, {})

    def test_the_main_arm_is_sent_what_no_trial_is_sent(self):
        texts = []
        plain = validate(expand({"steps": ["implement", "ai-review", "pr-text"], "step": {"ai-review": {"model": "opus"}}}, "mine"))
        for pipeline in (plain, reviewed()):
            self.setUp()
            run = self.to_review("main", pipeline)
            run = self.review(run, ("F1", "note", "a slow loop"))
            texts.append([re.sub(r"pack-\w+-\w+", "pack", self.sent_for(run, step)) for step in ("ai-review", "pr-text")])
        self.assertEqual(texts[0], texts[1])

    def test_a_made_up_prompt_name_stops_the_start_before_the_ticket_is_claimed(self):
        with self.assertRaisesRegex(Park, "made-up.md"):
            self.engine.start("repo", "DE-1", self.root, "main", reviewed({**TRIAL, "prompt": "made-up.md"}), self.source)
        self.assertNotIn("claimed", [e["type"] for e in self.engine.store.history()])


class Refused(Running):
    """The one rule on which round of a step may use the trial prompt."""

    def second_round(self, run):
        run = self.finish_agent(run, run.step_agent, "implement")
        self.assertEqual(run.current["id"], "ai-review")
        return run

    def assert_full(self, run, round_=1):
        self.assertIn(STRICT, self.sent(run, round_))
        self.assertNotIn(LIGHT, self.sent(run, round_))
        self.assertNotIn("ai-review", run.arms)

    def left(self):
        return [e["type"] for e in self.engine.store.history()].count("trial_left")

    def test_a_high_rating_with_no_cell_gets_the_full_prompt(self):
        self.assert_full(self.to_review("trial", risk="high"))

    def test_a_high_label_beats_a_low_rating(self):
        self.engine.risk_for = lambda run: "high"
        self.assert_full(self.to_review("trial"))

    def test_no_rating_and_no_label_gets_the_full_prompt(self):
        self.assert_full(self.to_review("trial", risk=""))

    def test_a_label_alone_rates_the_run(self):
        self.engine.risk_for = lambda run: "medium"
        self.assertIn(LIGHT, self.sent(self.to_review("trial", risk=""), 1))

    def test_a_ticket_raised_midway_gets_the_full_prompt_from_the_next_round_and_keeps_it(self):
        for by in ("label", "log"):
            with self.subTest(by=by):
                self.setUp()
                label = [""]
                self.engine.risk_for = lambda run: label[0]
                run = self.review(self.to_review("trial"), ("F1", "blocking", "it breaks"))
                if by == "label":
                    label[0] = "high"
                else:
                    self.rate("high")
                run = self.second_round(run)
                self.assert_full(run, 2)
                self.assertIn("Earlier rounds used a lighter rule", self.sent(run, 2))
                self.assertEqual(run.off_trial, {"ai-review": 1})
                label[0] = ""
                self.rate("low")
                run = self.second_round(self.review(run, ("F1", "blocking", "it breaks")))
                self.assert_full(run, 3)
                self.assertNotIn("Earlier rounds used a lighter rule", self.sent(run, 3))
                self.assertEqual(self.left(), 1)

    def test_a_retry_of_the_first_full_round_is_still_told_of_the_notes(self):
        run = self.review(self.to_review("trial"), ("F1", "blocking", "it breaks"))
        self.rate("high")
        run = self.engine.retry(self.park_gone(self.second_round(run)))
        self.assertIn("Earlier rounds used a lighter rule", max(self.engine.store.files(run).glob("prompt-ai-review-*.md")).read_text(encoding="utf-8"))

    def at_review(self, pipeline):
        self.rate("low")
        with drawing("trial"):
            return self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source, at=[s["id"] for s in pipeline["steps"]].index("ai-review"))

    def test_the_shipped_gated_pipeline_gets_the_full_prompt(self):
        gated = load("gated")
        next(s for s in gated["steps"] if s["id"] == "ai-review")["trial"] = TRIAL
        self.assertNotIn("pr-text", [s["id"] for s in gated["steps"]])
        self.assert_full(self.at_review(gated))

    def test_a_pr_text_before_the_review_doesnt_count(self):
        pipeline = reviewed(steps=("implement", "ai-review"))
        pipeline["steps"].insert(0, next(s for s in reviewed()["steps"] if s["id"] == "pr-text"))
        self.assert_full(self.at_review(pipeline))

    def test_a_low_or_medium_run_keeps_its_arm_over_two_rounds(self):
        for risk in ("low", "medium"):
            with self.subTest(risk=risk):
                self.setUp()
                run = self.second_round(self.review(self.to_review("trial", risk=risk), ("F1", "blocking", "it breaks")))
                self.assertIn(LIGHT, self.sent(run, 2))
                self.assertEqual((run.arms["ai-review"]["arm"], run.off_trial, self.left()), ("trial", {}, 0))

    def test_the_rule_doesnt_go_by_the_name_of_the_review(self):
        for risk, has, lacks in (("high", STRICT, LIGHT), ("", STRICT, LIGHT), ("low", LIGHT, STRICT)):
            with self.subTest(risk=risk):
                self.setUp()
                text = self.sent(self.to_review("trial", renamed(), risk=risk), 1, "my-review")
                self.assertIn(has, text)
                self.assertNotIn(lacks, text)

    def test_any_review_needs_a_pr_text_after_it(self):
        pipeline = renamed()
        pipeline["steps"] = [s for s in pipeline["steps"] if s["id"] != "pr-text"]
        self.rate("low")
        with drawing("trial"):
            run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source, at=1)
        self.assertIn(STRICT, self.sent(run, 1, "my-review"))

    def implement_on_trial(self, risk, key="DE-1", preparing=False):
        if risk:
            self.rate(risk)
        pipeline = validate(expand({"steps": ["implement", "ai-review"], "step": {"implement": {"trial": {"prompt": PAIR["prompt"], "share": 50}}}}, "mine"))
        with drawing("trial"):
            run = self.engine.start("repo", key, self.root, "main", pipeline, self.source, preparing=preparing)
        return run.arms.get("implement", {}).get("arm")

    def test_a_high_or_unrated_run_gets_no_trial_prompt_on_any_step(self):
        for risk, arm in (("high", None), ("", None), ("low", "trial")):
            with self.subTest(risk=risk):
                self.setUp()
                self.assertEqual(self.implement_on_trial(risk), arm)

    def test_a_planning_run_reads_the_rating_logged_for_its_ticket(self):
        self.engine.risk_for = lambda run: "low"
        self.assertIsNone(self.implement_on_trial("high", key="prep-DE-1", preparing=True))

    def test_a_ticket_named_prep_reads_its_own_rating(self):
        for key, preparing, arm in (("prep-docs", False, None), ("prep-prep-docs", True, None), ("docs", False, "trial")):
            with self.subTest(key=key, preparing=preparing):
                self.setUp()
                self.engine.store.note("repo", "prep-prep-docs", "rated", risk="high", by="you", suggested="")
                self.engine.store.note("repo", "prep-docs", "rated", risk="low", by="you", suggested="")
                self.assertEqual(self.implement_on_trial("", key=key, preparing=preparing), arm)

    def test_the_notes_of_a_renamed_review_reach_the_pr_text(self):
        run = self.to_review("trial", renamed())
        self.review(run, ("F1", "note", "a slow loop"), step="my-review")
        self.assertEqual(self.engine._gaps(run), ["- a slow loop"])

    def test_a_renamed_review_is_told_to_judge_its_own_reports_again(self):
        run = self.review(self.to_review("trial", renamed()), ("F1", "blocking", "it breaks"), step="my-review")
        self.rate("high")
        run = self.finish_agent(run, run.step_agent, "implement")
        text = self.sent(run, 2, "my-review")
        self.assertIn(STRICT, text)
        self.assertIn("Earlier rounds used a lighter rule", text)
        self.assertIn("/my-review-*.md`", text)
        self.assertEqual(run.off_trial, {"my-review": 1})

    def test_one_review_leaving_later_doesnt_repeat_the_paragraph_of_another(self):
        pipeline = reviewed(steps=("implement", "ai-review", "pr-text"))
        first = pipeline["steps"][1]
        first["then"] = {"CHANGES_NEEDED": {"goto": "implement", "max": 4}}
        pipeline["steps"].insert(2, first | {"id": "my-review"})
        pipeline = validate(pipeline)
        run = self.to_review("trial", pipeline)
        with drawing("trial"):
            run = self.review(run)
        run = self.review(run, ("F1", "blocking", "it breaks"), step="my-review")
        self.rate("high")
        run = self.finish_agent(run, run.step_agent, "implement")
        run = self.review(run)
        run = self.review(run, ("F1", "blocking", "it breaks"), step="my-review")
        run = self.finish_agent(run, run.step_agent, "implement")
        self.assertEqual(run.current["id"], "ai-review")
        self.assertEqual(run.off_trial, {"ai-review": 1, "my-review": 1})
        self.assertNotIn("Earlier rounds used a lighter rule", self.sent(run, 3))

    def test_a_security_mark_is_found_with_other_marks_around_it(self):
        run = self.to_review("trial")
        held = ("**Security:** a", "Security - b", "`Security`: c", "Unconfirmed: **Security:** d")
        listed = ("Securities e", "a slow security check")
        self.review(run, *((f"F{n}", "note", summary) for n, summary in enumerate(held + listed, 1)))
        self.assertEqual(self.engine._gaps(run), [*(f"- {summary}" for summary in listed), "- 4 notes about suspected security faults are left out here. The report of the review holds them."])

    def test_every_note_of_the_security_step_is_only_counted(self):
        pipeline = reviewed(steps=("implement", "ai-review", "security", "pr-text"))
        next(s for s in pipeline["steps"] if s["id"] == "security")["trial"] = TRIAL
        run = self.to_review("main", pipeline)
        with drawing("trial"):
            run = self.review(run)
        run = self.finish_agent(run, run.step_agent, "security", "## Findings\n\n### F1 note: an open redirect\n\nfile.py:1\n\nVERDICT: PASS\n")
        self.assertEqual(self.engine._gaps(run), ["- 1 note about a suspected security fault is left out here. The report of the review holds it."])

    def test_a_security_note_is_only_counted_in_the_pr_text(self):
        run = self.to_review("trial")
        run = self.review(run, ("F1", "note", "Security: a token in the log"), ("F2", "note", "Security: Unconfirmed: an open redirect"), ("F3", "note", "a slow loop"))
        self.assertEqual(run.current["id"], "pr-text")
        self.assertEqual(self.engine._gaps(run), ["- a slow loop", "- 2 notes about suspected security faults are left out here. The report of the review holds them."])
        text = (self.engine.store.files(run) / "prompt-pr-text-1.md").read_text(encoding="utf-8")
        self.assertIn("2 notes about suspected security faults", text)
        self.assertIn("Never describe the notes left out", text)
        self.assertNotIn("a token in the log", text)
        self.assertNotIn("open redirect", text)

    def test_a_retry_after_a_later_draw_keeps_the_notes_of_the_full_prompt_out(self):
        run = self.to_review("trial", reviewed({**TRIAL, "later": True}))
        run = self.review(run, ("F1", "blocking", "it breaks"), ("F2", "note", "the search box takes raw SQL"), ("F3", "blocking", "a leak"))
        with drawing("trial"):
            run = self.fixed(run)
        run = self.engine.retry(self.park_gone(run))
        run = self.review(run, ("F1", "note", "it breaks at night"), ("F3", "note", "Security: a leak"))
        self.assertEqual(run.current["id"], "pr-text")
        run = self.engine.retry(self.park_gone(run))
        self.assertEqual(self.engine._gaps(run), ["- it breaks at night", "- 1 note about a suspected security fault is left out here. The report of the review holds it."])
        for path in self.engine.store.files(run).glob("prompt-pr-text-*.md"):
            self.assertNotIn("raw SQL", path.read_text(encoding="utf-8"))

    def test_a_note_the_full_prompt_made_after_the_run_left_is_no_gap(self):
        run = self.review(self.to_review("trial"), ("F1", "blocking", "a leak"), ("F2", "note", "a slow loop"))
        self.rate("high")
        run = self.review(self.fixed(run), ("F1", "note", "a leak"))
        self.assertEqual(self.engine._gaps(run), ["- a slow loop"])

    def test_one_security_note_is_counted_in_the_singular(self):
        run = self.review(self.to_review("trial"), ("F1", "note", "security: a token in the log"))
        self.assertEqual(self.engine._gaps(run), ["- 1 note about a suspected security fault is left out here. The report of the review holds it."])

    def test_a_note_from_a_light_round_can_block_after_the_switch_and_others_stay_listed(self):
        pipeline = reviewed(steps=("implement", "ai-review", "security", "pr-text"))
        next(s for s in pipeline["steps"] if s["id"] == "security")["then"] = {"CHANGES_NEEDED": {"goto": "implement", "max": 2}}
        run = self.to_review("trial", pipeline)
        Path(run.worktree, "file.py").write_text("x\n", encoding="utf-8")  # so a repeat on unchanged code can be told
        run = self.review(run, ("F1", "note", "a slow loop"), ("F2", "note", "a lost row"))
        run = self.finish_agent(run, run.step_agent, "security", "## Findings\n\n### S1 blocking: a leak\n\nfile.py:1\n\nVERDICT: CHANGES_NEEDED\n")
        self.rate("high")
        run = self.fixed(run)
        self.assertEqual(self.engine._gaps(run), ["- a slow loop", "- a lost row"])
        run = self.review(run, ("F2", "blocking", "a lost row"))
        run = self.finish_agent(run, run.step_agent, "security", "## Findings\n\nVERDICT: PASS\n")
        self.assertEqual(run.current["id"], "implement")
        self.assertEqual(self.engine._gaps(run), ["- a slow loop"])


class OwnPrompt(Running):
    """A trial prompt of your own, on a step that isn't a review."""

    def setUp(self):
        super().setUp()
        mine = self.root / "mine"
        mine.mkdir()
        (mine / "skilled.md").write_text("/my-skill\nBuild it my way.\n", encoding="utf-8")
        env = mock.patch.dict(os.environ, {"WORKSHOP_PROMPTS": str(mine)})
        env.start()
        self.addCleanup(env.stop)
        self.pipeline = validate(expand({"steps": ["implement", "ai-review"], "step": {"implement": {"trial": {"prompt": "skilled.md", "share": 50}}}}, "mine"))

    def build(self, arm="trial"):
        self.rate("low")
        with drawing(arm):
            return self.engine.start("repo", "DE-1", self.root, "main", self.pipeline, self.source)

    def implement_sent(self, run):
        return max(self.engine.store.files(run).glob("prompt-implement-*.md"), key=lambda p: p.stat().st_mtime_ns).read_text(encoding="utf-8")

    def test_it_is_sent_with_the_contract_and_rules(self):
        text = self.implement_sent(self.build())
        self.assertIn("Build it my way.", text)
        self.assertIn(contract_text("contract.md").strip().splitlines()[0], text)

    def test_the_agent_keeps_the_skills_it_opens_with(self):
        for arm, keeps in (("trial", True), ("main", False)):
            with self.subTest(arm=arm), mock.patch("workshop.engine_steps.prose_skill", return_value="no-such-skill"), mock.patch("workshop.engine_steps.keeps_skills", return_value=False):
                self.setUp()
                run = self.build(arm)
                step = {k: v for k, v in run.current.items() if k != "skills"}
                self.assertEqual(self.engine._keeps_skills(run, step | {"fresh": True}), keeps)

    def test_a_rethink_gets_it_too(self):
        run = self.park_gone(self.build())
        (self.engine.store.files(run) / RETHINK_OPEN).write_text("None is left open.", encoding="utf-8")
        run.next_prompt = RETHINK
        self.engine.save(run)
        self.engine.retry(run)
        self.assertIn("Build it my way.", self.implement_sent(run))


class ModelRefused(Running):
    def test_it_doesnt_move_a_prompt_alone_to_the_main_arm(self):
        run = self.to_review("trial")
        self.tools.refused_model = "no access to this model"
        self.tools.api_failed = (self.tools.refused_model, False)  # as it ends the turn
        self.tools.statuses[run.step_agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(run.model_refused, {})


class AdrRule(Running):
    def test_an_adr_contradiction_still_blocks_where_the_prompt_is_the_strict_one(self):
        for arm, trial in (("main", TRIAL), ("trial", {"model": "sonnet", "share": 50})):
            with self.subTest(arm=arm, trial=trial):
                self.setUp()
                self.engine.keeps_adrs = lambda run: True
                self.tools.files_at = {("origin/main", "docs/adr/0001-keep.md"): "# Keep it\n\nPaths: `app.py`\n"}
                self.tools.touched_files = ["app.py"]
                run = self.to_review(arm, reviewed(trial))
                self.assertIn("contradicts one of these ADRs is a `blocking` finding", self.sent(run, 1))


class PrText(unittest.TestCase):
    def test_a_gap_left_out_is_named(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "pr.md")
            path.write_text("DE-1 x\n\n## Known gaps\n\n- one\n\n## How to revert\n\nRevert.\n", encoding="utf-8")
            self.assertEqual(pr_text(path, "DE-1", [], gaps=["- one"])[2], "")
            self.assertIn("- two", pr_text(path, "DE-1", [], gaps=["- one", "- two"])[2])


class Docs(unittest.TestCase):
    def test_the_lines_in_the_page_give_every_low_and_medium_cell_the_trial(self):
        import tempfile
        import tomllib

        from workshop.pipeline import shipped_steps

        page = Path(__file__).resolve().parents[1] / "workshop" / "features" / "trial.md"
        blocks = (b.split("```")[0] for b in page.read_text(encoding="utf-8").split("```toml\n")[1:])
        block = next(b for b in blocks if "ai-review-light.md" in b)
        self.assertEqual(tomllib.loads(block)["steps"], shipped_steps("ticket"))
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": tmp, "WORKSHOP_REPOS": f"{tmp}/none"}):
            Path(tmp, "ticket.toml").write_text(block, encoding="utf-8")
            for name, (_, pipeline, _) in profiles.table({}).items():
                with self.subTest(cell=name):
                    self.assertEqual(next(s for s in pipeline["steps"] if s["id"] == "ai-review")["trial"], TRIAL)


if __name__ == "__main__":
    unittest.main()
