"""interview-work-item and write-work-item, with each value of `parts`, beside the four steps they take over from."""

import isolation  # noqa: F401
import random
import tempfile
import unittest
from pathlib import Path

from fakes import FakeThrottle, FakeWorkItems, FakeTools
from workshop.engine import Engine
from workshop.engine_base import AGENT_MARK, AGENT_NAME
from workshop.pipeline import PREPARES, expand, load, validate
from workshop.sources import PrepareSource
from workshop.store import Store

BOTH = ["requirements", "design"]
WRITES = {"requirements": ("## Requirements\n\n### What", "planned"), "design": ("## Design\n\n### What", "designed")}
# Each new step and the old one that prepared the same parts.
PAIRS = (
    ("interview-work-item", ["requirements"], "requirements"),
    ("interview-work-item", ["design"], "design"),
    ("interview-work-item", BOTH, "grill-plan"),
    ("write-work-item", ["requirements"], "requirements"),
    ("write-work-item", ["design"], "design"),
    ("write-work-item", BOTH, "draft-plan"),
)


def pipeline(step, parts=None, then=("queue",)):
    return validate(expand({"steps": [step, *then], **({"step": {step: {"parts": parts}}} if parts else {})}, "mine"))


class Talk(unittest.TestCase):
    """A run that prepares work item 7, and all it does to the work item."""

    def setUp(self):
        self.fresh()

    def fresh(self):
        self.root = Path(tempfile.mkdtemp())
        self.tools, self.work_item, self.calls = FakeTools(self.root), FakeWorkItems(), []
        self.source = PrepareSource(self.work_item, {})
        self.work_item.label, self.work_item.queue = "ai", ["3"]
        self.work_item.forward = lambda key, move: self.calls.append(("forward", key, move))
        self.work_item.hand_on = lambda key, target, what: self.calls.append(("hand_on", key, target, what))
        self.work_item.add_part = lambda original, blocker, title, body: self.calls.append(("add_part", blocker, title, body)) or f"8{len(self.calls)}"
        self.source.set_estimate = lambda key, value: self.calls.append(("estimate", key, value))
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: self.source, FakeThrottle(), clock=lambda: 1000.0)
        self.engine.off_list_for = lambda run, keys: ""
        self.engine.store.write("queue.json", {"r": ["3"]})

    def start(self, steps, until=1):
        return self.engine.start("r", "prep-7", self.root, "main", steps, self.source, preparing=True, until=until)

    def agree(self, run, text="### What\n\nA thing.\n\nQUEUE: hold\nVERDICT: READY\n"):
        self.engine._report(run, run.current).write_text(text)
        self.tools.statuses[run.step_agent] = "idle"
        return self.engine.advance(run)

    def prompt(self):
        return self.tools.prompts[-1][1]

    def untouched(self):
        self.assertEqual((self.work_item.text, self.work_item.tags, self.work_item.reports, self.calls), ("Body", [], [], []))


class StartToSignOff(Talk):
    def test_each_step_writes_the_section_and_label_of_its_parts_and_nothing_before_the_yes(self):
        for step, parts, _ in PAIRS:
            with self.subTest(step=step, parts=parts):
                self.fresh()
                run = self.start(pipeline(step, parts))
                self.assertEqual((run.current["id"], run.current["parts"]), (step, parts))
                self.tools.statuses[run.step_agent] = "idle"
                run = self.engine.advance(run)
                self.assertEqual((run.stands, run.label), ("working", "held"))
                self.untouched()
                run = self.agree(run)
                section, label = WRITES[parts[-1]]
                self.assertTrue(self.work_item.text.startswith(section), self.work_item.text)
                self.assertEqual((run.stands, run.landed, self.work_item.tags), ("finished", label, [label]))

    def test_the_prompt_asks_only_for_its_parts(self):
        about_design = ("{queued}", "QUEUE:", "PR:", "OWNS:", "ESTIMATE:", "split into PRs", "agree the split", "### Release steps", "alternatives dropped", "its alternatives")
        for step, parts, _ in PAIRS:
            with self.subTest(step=step, parts=parts):
                self.fresh()
                self.source.estimate_choices = lambda key: ["Small"]
                self.start(pipeline(step, parts))
                said = self.prompt()
                self.assertNotIn("<!--", said)
                self.assertNotRegex(said, r"\{[a-z]+\}")
                if parts == ["requirements"]:
                    for words in about_design:
                        self.assertNotIn(words, said)
                else:
                    self.assertIn("`QUEUE:`", said)
                    self.assertIn("`PR:`", said)
                alone = parts == ["design"]
                self.assertEqual(("the work item's own `## Requirements` section holds them" in said, "Don't reopen what was agreed in the requirements" in said), (alone, alone))
                self.assertEqual("who this is for" in said, "requirements" in parts)

    def test_the_design_reads_what_the_requirements_step_wrote_in_the_same_run(self):
        for first, second in (("interview-work-item", "write-work-item"), ("write-work-item", "interview-work-item")):
            with self.subTest(first=first):
                self.fresh()
                run = self.agree(self.start(pipeline(f"{first}-requirements", then=(f"{second}-design", "queue")), until=2))
                self.assertEqual((run.stands, run.current["id"]), ("working", f"{second}-design"))
                written = self.engine.store.files(run) / "requirements.md"
                self.assertTrue(written.exists())
                self.assertIn(f"Read `{written}` if it exists", self.prompt())

    def test_each_agent_has_a_name_herdr_takes_that_no_other_step_or_work_item_has(self):
        names = set()
        for key in ("prep-1", "prep-2"):
            for id in PREPARES:
                self.fresh()
                run = self.engine.start("r", key, self.root, "main", pipeline(id), self.source, preparing=True, until=1)
                self.assertLessEqual(len(run.step_agent), AGENT_NAME)
                self.assertEqual(run.step_agent[:AGENT_MARK], run.agent[:AGENT_MARK])
                names.add(run.step_agent)
        self.assertEqual(len(names), 2 * len(PREPARES))


class OldAndNewAgree(Talk):
    """The same report gives the same work item, whichever step wrote it. The old steps are still in steps.toml, so they run as they are."""

    LINES = (
        ["HANDOFF: 9 | Do the rest."], ["HANDOFF: 9 | One.", "HANDOFF: 10 | Two."], ["ESTIMATE: Small"], ["PR: One", "PR: Two"], ["PR: One | S", "PR: Two | M | alone", "PR: Three | L"],
        ["OWNS: 1 src/a.py docs/"], ["PR: One", "PR: Two", "OWNS: 1 src/a.py", "OWNS: 2 src/b.py tests/"], ["PR: One", "PR: Two | S | alone", "PR: Three | S | alone", "OWNS: 2 same.py", "OWNS: 3 same.py"],
        ["## Decision", "", "Ask: B?", "", "### More"], ["### Summary", "", "Short."], ["### Release steps", "", "- Run it."], ["HANDOFF: nobody at all"],
    )

    def report(self, rand):
        body = ["### What", "", "A thing.", ""]
        for lines in rand.sample(self.LINES, rand.randint(0, 3)):
            body += [*lines, ""]
        return "\n".join([*body, *rand.choice(([], ["QUEUE: hold"], ["QUEUE: 1"], ["QUEUE: 2"], ["QUEUE: 9"])), "VERDICT: READY", ""])

    def left(self, steps, report):
        """Everything a yes leaves behind, but for the names of the step and its run."""
        self.fresh()
        run = self.agree(self.start(steps), report)
        first = steps["steps"][0]
        named = {first["prompt"], f"{steps['name']}.{first['id']}", f"{steps['name']} steps"}
        events = [{k: v for k, v in e.items() if k not in ("at", "step", "version")} for e in self.engine.store.history() if e["type"] not in ("step", "spent")]
        for event in events:
            if event["type"] == "claimed":
                event["parts"] = {part: held for part, held in event["parts"].items() if part not in named}
        here = lambda text: str(text).replace(str(self.root), "ROOT").replace(self.engine._report(run, steps["steps"][0]).name, "REPORT.md")  # noqa: E731
        kept = {path.name: path.read_text() for path in sorted((self.root / "state").rglob("*.json")) if path.name in ("queue.json", "record.json")}
        return (run.stands, run.landed, run.landed_as, here(run.reason), self.work_item.text, self.work_item.tags, self.work_item.reports, self.work_item.moves, self.calls, here(events), kept)

    def test_a_yes_to_the_same_report_writes_the_same(self):
        rand = random.Random(1199)
        seen = set()
        for step, parts, old in PAIRS:
            for _ in range(25):
                report = self.report(rand)
                with self.subTest(step=step, parts=parts, report=report):
                    before = self.left(pipeline(old), report)
                    self.assertEqual(self.left(pipeline(step, parts), report), before)
                    seen.add(before[:2])
        self.assertLessEqual({("finished", "queued"), ("finished", "designed"), ("finished", "planned")}, seen)
        self.assertIn("stop", {status for status, _ in seen})


class SavedRuns(Talk):
    def test_a_run_part_way_through_an_old_step_takes_your_yes_and_moves_on(self):
        for old, label in (("requirements", "planned"), ("design", "designed"), ("grill-plan", "designed"), ("draft-plan", "designed")):
            with self.subTest(old):
                self.fresh()
                self.start(pipeline(old), until=2)
                run = self.agree(self.engine.store.load("r", "prep-7"))
                self.assertEqual((self.work_item.tags, run.stands, run.current["id"]), ([label], "working", "queue"))

    def test_an_old_draft_that_ends_in_a_talk_goes_on_to_the_new_one(self):
        self.becomes("draft-plan", None, "TALK", "interview-work-item", BOTH, "sonnet")
        self.becomes("draft-plan", None, "TALK_LARGE", "interview-work-item-requirements", ["requirements"], "opus")

    def test_a_new_draft_becomes_the_talk_over_its_own_parts(self):
        self.becomes("write-work-item", BOTH, "TALK", "interview-work-item", BOTH, "sonnet")
        self.becomes("write-work-item", BOTH, "TALK_LARGE", "interview-work-item-requirements", ["requirements"], "opus")
        self.becomes("write-work-item", ["requirements"], "TALK", "interview-work-item-requirements", ["requirements"], "opus")
        self.becomes("write-work-item", ["design"], "TALK", "interview-work-item-design", ["design"], "opus")

    def becomes(self, draft, parts, verdict, talk, covers, model):
        with self.subTest(draft=draft, parts=parts, verdict=verdict):
            self.fresh()
            run = self.start(pipeline(draft, parts))
            files = self.engine.store.files(run)
            (files / "draft.md").write_text("### Summary\n\nA draft.\n")
            run = self.agree(self.engine.store.load("r", "prep-7"), f"VERDICT: {verdict}\n")
            self.assertEqual((run.stands, run.current["id"], run.current["parts"], run.current["model"], run.current["effort"]), ("working", talk, covers, model, "medium"))
            self.untouched()
            for name in ("draft.md", "annotations.md"):
                self.assertIn(f"`{files}/{name}`", self.prompt())
            if covers == ["design"]:  # its prompt looks for the draft's report, which the talk has the name of
                self.assertEqual((files / "design-1.md").read_text(), "VERDICT: TALK\n")
            run = self.agree(run)
            self.assertEqual((run.stands, self.work_item.tags), ("finished", [WRITES[covers[-1]][1]]))

    def test_a_draft_of_one_part_offers_no_large_talk(self):
        for parts in (["requirements"], ["design"]):
            with self.subTest(parts=parts):
                self.fresh()
                run = self.start(pipeline("write-work-item", parts))
                self.assertEqual(run.current["verdict"], ["READY", "TALK"])
                self.assertNotIn("TALK_LARGE", self.prompt())

    def test_a_work_item_an_old_step_planned_starts_at_the_design_and_reads_the_work_item(self):
        steps = load("prepare")
        run = self.engine.start("r", "prep-7", self.root, "main", steps, self.source, preparing=True, at=1, until=2)
        self.assertEqual(run.current["id"], "interview-work-item-design")
        self.assertFalse((self.engine.store.files(run) / "requirements.md").exists())
        self.assertIn("the work item's own `## Requirements` section holds them", self.prompt())


if __name__ == "__main__":
    unittest.main()
