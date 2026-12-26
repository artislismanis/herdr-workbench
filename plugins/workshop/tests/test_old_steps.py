"""A step under an old name, in a saved run or a pipeline of your own: docs/reference/run-files.md, An old step in a saved run."""

import isolation  # noqa: F401
import copy
import json
import os
import random
import re
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from unittest import mock

from test_work_item import BOTH, Talk, pipeline
from workshop import profiles, saved_names, store as store_module
from workshop.pipeline import OLD_STEPS, PipelineError, blocks, expand, shipped, validate
from workshop.saved_names import RUNS
from workshop.store import FORMAT, Run, run_from

PLUGIN = Path(__file__).resolve().parents[1]
NEW = {"requirements": "interview-work-item-requirements", "design": "interview-work-item-design", "grill-plan": "interview-work-item", "draft-plan": "write-work-item"}
PARTS = {"requirements": ["requirements"], "design": ["design"], "grill-plan": BOTH, "draft-plan": BOTH}
# The settings each old step had in steps.toml, which a saved run of it holds.
TOOLS = ["Bash", "Read", "Write", "Agent", "Skill", "ToolSearch", "WebFetch", "WebSearch", "Monitor", "TaskStop"]
TALK = {"kind": "agent", "interactive": True, "fresh": True, "read_only": True, "tools": [*TOOLS, "AskUserQuestion"], "effort": "medium", "verdict": ["READY"]}
DESIGNS = {"stage": "Design", "section": "Design", "label": "designed", "queues": True}
OLD = {
    "requirements": TALK | {"stage": "Plan", "prompt": "grill-requirements.md", "model": "opus", "section": "Requirements", "label": "planned"},
    "design": TALK | DESIGNS | {"prompt": "grill-design.md", "model": "opus"},
    "grill-plan": TALK | DESIGNS | {"prompt": "grill-plan.md", "model": "sonnet"},
    "draft-plan": TALK | DESIGNS | {"prompt": "draft-plan.md", "model": "sonnet", "tools": TOOLS, "verdict": ["READY", "TALK", "TALK_LARGE"]},
}


def old_code():
    """Workshop as it was: a saved step runs under its own name and settings."""
    return mock.patch.object(store_module, "move_old_steps", lambda steps: {})


def saved_step(old, **changes):
    return {"id": old} | OLD[old] | changes


def run_text(steps, **fields):
    run = Run("r", "7", "/", "main", {"name": "mine", "steps": copy.deepcopy(steps)}, **fields)
    return json.dumps(saved_names.writer(RUNS)({"format": FORMAT} | asdict(run)))


def loaded(steps, **fields):
    return run_from(run_text(steps, **fields), Path("r--7.json"))


class OldRuns(Talk):
    """Runs saved by workshop when it shipped the old steps."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for step in OLD.values():
            (Path(folder.name) / step["prompt"]).write_text("Talk it over.\n", encoding="utf-8")
        patcher = mock.patch.dict(os.environ, {"WORKSHOP_PROMPTS": folder.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        super().setUp()

    def old_pipeline(self, old):
        return {"name": "mine", "steps": [saved_step(old), *expand({"steps": ["queue"]}, "mine")["steps"]]}

    def saved_run(self, old):
        """A run part way through an old step, its agent at work and its run file holding the full old settings."""
        self.fresh()
        with old_code():
            run = self.start(self.old_pipeline(old), until=2)
        self.assertEqual(json.loads(self.engine.store.path("r", "prep-7").read_text(encoding="utf-8"))["pipeline"]["steps"][0], saved_step(old))
        return run

    def test_each_old_run_loads_at_the_new_step_takes_your_yes_and_moves_on(self):
        for old, section, label in (("requirements", "Requirements", "planned"), ("design", "Design", "designed"), ("grill-plan", "Design", "designed"), ("draft-plan", "Design", "designed")):
            with self.subTest(old):
                agent = self.saved_run(old).step_agent
                run = self.engine.store.load("r", "prep-7")
                step = run.current
                self.assertEqual((step["id"], step["parts"], step["model"], step["output"], run.step_agent), (NEW[old], PARTS[old], OLD[old]["model"], f"{old}.md", agent))
                self.assertTrue(shipped(step["prompt"]))
                (self.engine.store.files(run) / f"{old}.md").write_text("### What\n\nA thing.\n\nQUEUE: hold\nVERDICT: READY\n", encoding="utf-8")  # as its agent was told to
                self.tools.statuses[agent] = "idle"
                run = self.engine.advance(run)
                self.assertTrue(self.work_item.text.startswith(f"## {section}\n\n### What"), self.work_item.text)
                self.assertEqual((self.work_item.tags, run.stands, run.current["id"]), ([label], "working", "queue"))

    def test_an_old_draft_that_ends_in_a_talk_goes_on_to_the_same_one(self):
        for verdict, talk, covers in (("TALK", "interview-work-item", BOTH), ("TALK_LARGE", "interview-work-item-requirements", ["requirements"])):
            with self.subTest(verdict):
                self.saved_run("draft-plan")
                run = self.engine.store.load("r", "prep-7")
                (self.engine.store.files(run) / "draft.md").write_text("### Summary\n\nA draft.\n", encoding="utf-8")
                run = self.agree(run, f"VERDICT: {verdict}\n")
                self.assertEqual((run.stands, run.current["id"], run.current["parts"]), ("working", talk, covers))
                self.untouched()

    LINES = (
        ["HANDOFF: 9 | Do the rest."], ["HANDOFF: 9 | One.", "HANDOFF: 10 | Two."], ["ESTIMATE: Small"], ["PR: One", "PR: Two"], ["PR: One | S", "PR: Two | M | alone", "PR: Three | L"],
        ["OWNS: 1 src/a.py docs/"], ["PR: One", "PR: Two", "OWNS: 1 src/a.py", "OWNS: 2 src/b.py tests/"], ["PR: One", "PR: Two | S | alone", "PR: Three | S | alone", "OWNS: 2 same.py", "OWNS: 3 same.py"],
        ["## Decision", "", "Ask: B?", "", "### More"], ["### Summary", "", "Short."], ["### Release steps", "", "- Run it."], ["HANDOFF: nobody at all"],
    )

    def report(self, rand, verdicts):
        body = ["### What", "", "A thing.", ""]
        for lines in rand.sample(self.LINES, rand.randint(0, 3)):
            body += [*lines, ""]
        return "\n".join([*body, *rand.choice(([], ["QUEUE: hold"], ["QUEUE: 1"], ["QUEUE: 2"], ["QUEUE: 9"])), f"VERDICT: {rand.choice(verdicts)}", ""])

    def left(self, run, steps, report):
        """Everything a report leaves behind, but for the names of the step and its run."""
        first = run.current
        run = self.agree(run, report)
        events = [{k: v for k, v in e.items() if k not in ("at", "step", "version")} for e in self.engine.store.history() if e["type"] not in ("step", "spent")]
        for event in events:
            if event["type"] == "claimed":
                del event["parts"]  # hashes of the step and its prompts, by name
        here = lambda text: str(text).replace(str(self.root), "ROOT").replace(self.engine._report(run, first).name, "REPORT.md")  # noqa: E731
        kept = {path.name: path.read_text() for path in sorted((self.root / "state").rglob("*.json")) if path.name in ("queue.json", "record.json")}
        # The talk a draft turns into is a step of its own, so its name stays.
        talk = run.current and run.current["id"] != first["id"] and run.current["id"]
        return (run.stands, run.landed, run.landed_as, talk, here(run.reason), self.work_item.text, self.work_item.tags, self.work_item.reports, self.work_item.moves, self.calls, here(events), kept)

    def test_the_same_report_leaves_the_same_from_an_old_step_and_the_one_that_replaces_it(self):
        rand = random.Random(1301)
        seen = set()
        for old in OLD_STEPS:
            for _ in range(20):
                report = self.report(rand, OLD[old]["verdict"])
                with self.subTest(old, report=report):
                    self.fresh()
                    with old_code():
                        steps = self.old_pipeline(old)
                        before = self.left(self.start(steps), steps, report)
                    self.fresh()
                    steps = pipeline(NEW[old])
                    self.assertEqual(self.left(self.start(steps), steps, report), before)
                    self.saved_run(old)
                    run = self.engine.store.load("r", "prep-7")
                    run.until = 1  # as the other two, so it ends at the step
                    self.engine.store.save(run)
                    self.assertEqual(self.left(run, self.old_pipeline(old), report), before)
                    seen.add((before[0], before[1], before[3]))
        self.assertLessEqual({("finished", "queued", None), ("finished", "designed", None), ("finished", "planned", None)}, {(status, landed, talk or None) for status, landed, talk in seen})
        self.assertLessEqual({"interview-work-item", "interview-work-item-requirements"}, {talk for _, _, talk in seen})
        self.assertIn("stop", {status for status, _, _ in seen})


class SavedNames(unittest.TestCase):
    def test_every_field_that_names_a_step_moves_with_it(self):
        other = {"id": "approve", "kind": "gate", "report": "design", "then": {"REJECTED": {"goto": "design", "max": 2, "last": "design"}}}
        run = loaded(
            [saved_step("design"), other],
            loops={"design": 1, "design#": 2, "design@": 3, "rework#": 1}, ran=["design"], last=["design", "READY"], sent_back="design", senders=["design", "qa"], reworking=["approve", "design", "1"],
            reads={"design": ["t", "PASS"]}, seen_by={"design": "t"}, passed={"design": ["t", "h"]}, denied_step={"design": ["design"]}, arms={"design": {"arm": "trial"}}, model_refused={"design": "no"}, off_trial={"design": 1},
            send_backs={"design": 1}, ruled={"design:missing": 1}, rungs={"design": {"event": {"by": "design"}}}, premises={"design": [{"sender": "design qa", "premise": "design"}]}, diagnosis={"design": "asked"},
            note={"step": "design", "by": "design"}, noted={"by": "design", "text": "design"}, told="design", cut_step="design", unvetted="design", restarted=["design", "missing", "why"], limit_cut={"window": "weekly", "replace": "design"},
            prompted_with=["fix.md", "design", "/runs/r--7/design.md"], premise_round=["fix.md", "design"], rules_from=["/w", 1.0, "design", "h"], reason="design", files_planned=["design"],
        )
        new = "interview-work-item-design"
        step, gate = run.pipeline["steps"]
        self.assertEqual((step["id"], step["parts"], gate["report"], gate["then"]["REJECTED"]), (new, ["design"], new, {"goto": new, "max": 2, "last": new}))
        self.assertEqual(run.loops, {new: 1, f"{new}#": 2, f"{new}@": 3, "rework#": 1})
        self.assertEqual((run.ran, run.last, run.sent_back, run.senders, run.reworking), ([new], [new, "READY"], new, [new, "qa"], ["approve", new, "1"]))
        for name in ("reads", "seen_by", "passed", "denied_step", "arms", "model_refused", "off_trial", "send_backs", "rungs", "premises", "diagnosis"):
            with self.subTest(name):
                self.assertEqual(list(getattr(run, name)), [new])
        self.assertEqual((run.ruled, run.denied_step[new], run.rungs[new]["event"]["by"]), ({f"{new}:missing": 1}, ["design"], new))
        self.assertEqual((run.premises[new], run.note, run.noted), ([{"sender": f"{new} qa", "premise": "design"}], {"step": new, "by": new}, {"by": new, "text": "design"}))
        self.assertEqual((run.told, run.cut_step, run.unvetted, run.restarted), (new, new, new, [new, "missing", "why"]))
        self.assertEqual(run.limit_cut, {"window": "weekly", "replace": new})
        self.assertEqual((run.prompted_with, run.premise_round, run.rules_from), (["fix.md", new, "/runs/r--7/design.md"], ["fix.md", new], ["/w", 1.0, new, "h"]))
        self.assertEqual((run.reason, run.files_planned, step["output"]), ("design", ["design"], "design.md"))  # no step names these

    def test_loading_a_moved_run_again_changes_nothing(self):
        rand = random.Random(1301)
        ids = [*OLD_STEPS, *NEW.values(), "build"]
        for _ in range(300):
            steps = []
            for id in rand.sample(ids, rand.randint(1, 5)):
                kind = rand.choice(["agent", "agent", "gate", "command"])
                step = saved_step(id) if id in OLD and kind == "agent" else {"id": id, "kind": kind, "prompt": "mine.md"}
                if rand.random() < 0.5:
                    step["then"] = {"FAILED": {"goto": rand.choice(ids), "max": 1}}
                steps.append(step)
            fields = {
                "loops": {rand.choice(ids) + rand.choice(["", "#", "@"]): 1 for _ in range(3)}, "ran": rand.sample(ids, 2), "last": [rand.choice(ids), "READY"], "sent_back": rand.choice(ids),
                "premises": {rand.choice(ids): [{"sender": f"{rand.choice(ids)} {rand.choice(ids)}", "premise": "x"}]}, "reads": {rand.choice(ids): ["t", "PASS"]},
            }
            with self.subTest(steps=[(s["id"], s["kind"]) for s in steps], fields=fields):
                once = loaded(steps, **fields)
                twice = run_from(json.dumps(saved_names.writer(RUNS)({"format": FORMAT} | asdict(once))), Path("r--7.json"))
                self.assertEqual(asdict(twice), asdict(once))
                again = copy.deepcopy(asdict(once))
                self.assertEqual(store_module._moved_steps(again), asdict(once))

    def test_beside_its_replacement_an_old_step_keeps_its_name(self):
        for old, new in NEW.items():
            with self.subTest(old):
                run = loaded([saved_step(old), {"id": new, "kind": "agent", "prompt": "mine.md"}], loops={old: 1}, ran=[old])
                step = run.pipeline["steps"][0]
                self.assertEqual((step["id"], step["prompt"], step["parts"], step["model"]), (old, blocks()[new.removesuffix(f"-{old}")]["prompt"], PARTS[old], OLD[old]["model"]))
                self.assertEqual((run.loops, run.ran), ({old: 1}, [old]))

    def test_a_gate_or_command_under_an_old_name_stays_as_it_is(self):
        for old in ("design", "requirements"):
            for step in ({"id": old, "kind": "gate", "report": "build"}, {"id": old, "kind": "command", "verdict": ["PASS", "FAILED"]}):
                with self.subTest(old, kind=step["kind"]):
                    run = loaded([{"id": "build", "kind": "agent", "prompt": "build.md"}, step], loops={old: 1}, ran=[old])
                    self.assertEqual((run.pipeline["steps"][1], run.loops, run.ran), (step, {old: 1}, [old]))


class OwnPipelines(unittest.TestCase):
    def test_an_old_step_runs_at_the_new_one_with_its_old_model_and_report(self):
        for old in OLD_STEPS:
            with self.subTest(old):
                step = validate(expand({"steps": [old, "queue"]}, "mine"))["steps"][0]
                wanted = {key: OLD[old].get(key) for key in ("stage", "model", "section", "label", "queues", "verdict", "tools")}
                self.assertEqual({key: step.get(key) for key in wanted}, wanted)
                self.assertEqual((step["id"], step["parts"], step["output"]), (NEW[old], PARTS[old], f"{old}.md"))
                self.assertTrue(shipped(step["prompt"]))

    def test_your_settings_for_an_old_step_still_apply(self):
        table = {"model": "haiku", "section": "Requirements", "label": "planned", "stage": "Mine", "queues": False, "output": "mine.md", "prompt": "mine.md"}
        for old in OLD_STEPS:
            with self.subTest(old):
                step = validate(expand({"steps": [old], "step": {old: table}}, "mine"))["steps"][0]
                self.assertEqual({key: step[key] for key in table}, table)

    def test_a_setting_that_names_an_old_prompt_gets_the_new_one(self):
        step = expand({"steps": ["design"], "step": {"design": {"prompt": "grill-design.md"}}}, "mine")["steps"][0]
        self.assertEqual(step["prompt"], "interview-work-item.md")

    def test_a_goto_and_a_report_can_name_an_old_step(self):
        for old in OLD_STEPS:
            with self.subTest(old):
                raw = {"steps": [old, "approve"], "step": {"approve": {"report": old, "then": {"REJECTED": {"goto": old, "max": 1, "last": old}}}}}
                kept = copy.deepcopy(raw)
                gate = validate(expand(raw, "mine"))["steps"][1]
                self.assertEqual((gate["report"], gate["then"]["REJECTED"]), (NEW[old], {"goto": NEW[old], "max": 1, "last": NEW[old]}))
                self.assertEqual(raw, kept)

    def test_an_old_step_beside_its_replacement_is_refused(self):
        for old, new in NEW.items():
            with self.subTest(old), self.assertRaisesRegex(PipelineError, f"{old} and {new} do the same work"):
                expand({"steps": [new, old]}, "mine")

    def test_an_old_step_still_takes_no_parts(self):
        with self.assertRaisesRegex(PipelineError, "only interview-work-item and write-work-item take parts"):
            expand({"steps": ["design"], "step": {"design": {"parts": ["design"]}}}, "mine")

    def test_a_gate_of_your_own_under_an_old_name_is_yours(self):
        raw = {"steps": ["build", "design", "interview-work-item-design"], "step": {"design": {"kind": "gate", "report": "build"}}}
        self.assertEqual(validate(expand(raw, "mine"))["steps"][1], {"id": "design", "kind": "gate", "report": "build"})

    def test_a_cell_setting_for_an_old_step_your_pipeline_lacks_changes_nothing(self):
        built = profiles.build("S-low", {"step": {"design": {"model": "haiku"}}})
        self.assertNotIn("design", [step["id"] for step in built["steps"]])


class NoneShipped(unittest.TestCase):
    def test_no_old_step_or_prompt_ships(self):
        self.assertFalse(set(OLD_STEPS) & set(blocks()))
        for old in OLD:
            with self.subTest(old):
                self.assertFalse(shipped(OLD[old]["prompt"]))

    def test_no_step_is_named_with_a_word_for_self_review(self):
        docs = PLUGIN.parents[1] / "docs"
        files = [PLUGIN / "steps.toml", PLUGIN / "workshop" / "stats.py", PLUGIN / "workshop" / "share.py", *(PLUGIN / "pipelines").glob("*.toml"), *(PLUGIN / "workshop" / "prompts").glob("*.md"), *docs.rglob("*.md")]
        # `self-reviewed`, the saved `self_reviewed` and a saved prompt's name are no step's name.
        named = re.compile(r"(?<!prompt-)self[-_]review(?!ed)|independent[-_]review(?!er)|\bimplement\b")
        self.assertEqual([(file.name, found[0]) for file in files for found in named.finditer(file.read_text(encoding="utf-8"))], [])


if __name__ == "__main__":
    unittest.main()
