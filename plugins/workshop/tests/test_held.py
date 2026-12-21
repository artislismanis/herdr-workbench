import isolation  # noqa: F401
import ast
import re
import tomllib
import unittest
from pathlib import Path

from workshop import boardview, settle, store
from workshop.reasons import REASONS
from workshop.store import Run

HERE = Path(__file__).resolve().parent
CODE = HERE.parent / "workshop"
HERDR = HERE.parents[2] / "herdr" / "config.toml"
STEPS = {"name": "x", "steps": [{"id": "plan", "kind": "agent", "prompt": "tasks.md"}, {"id": "pr", "kind": "draft_pr"}]}


def run(**fields):
    return Run(repo="r", key="1", repo_path="/", base="main", pipeline=STEPS, **fields)


def sidebar_rules():
    rows = tomllib.loads(HERDR.read_text(encoding="utf-8"))["ui"]["sidebar"]["spaces"]["rows"]
    return next(part["rules"] for row in rows for part in row if isinstance(part, dict) and part.get("token") == "$workshop")


def colour_of(text):
    return next((rule["fg"] for rule in sidebar_rules() if text.startswith(rule["starts_with"])), None)


class States(unittest.TestCase):
    def test_a_run_is_working_held_or_done(self):
        self.assertEqual(("working", "held"), store.ACTIVE)
        self.assertEqual({"working", "held"}, set(store.NAMES))
        self.assertEqual("held", run(state="held", reason="failed").label)
        self.assertEqual("working", run().label)

    def test_a_held_run_is_failing_planned_or_a_talk_by_its_word(self):
        found = {word: (run(state="held", reason=word).failing, run(state="held", reason=word).planned, run(state="held", reason=word).talking) for word in ("failed", "asks", "talk", "queued")}
        self.assertEqual({"failed": (True, False, False), "asks": (False, True, False), "talk": (False, False, True), "queued": (False, False, True)}, found)

    def test_a_talk_keeps_going_and_a_stop_does_not(self):
        self.assertTrue(run(state="held", reason="talk").going)
        self.assertFalse(run(state="held", reason="asks").going)
        self.assertTrue(run(state="working", reason="limit").limited)

    def test_the_fields_a_command_prints_have_state_reason_and_detail(self):
        shown = store.run_fields(run(state="held", reason="asks", detail="plan asks: Which?"))
        self.assertEqual(("held", "asks", "plan asks: Which?"), (shown["state"], shown["reason"], shown["detail"]))
        self.assertFalse({"status", "held", "your_turn"} & shown.keys())


class Sidebar(unittest.TestCase):
    def test_a_failure_is_red_and_any_other_hold_yellow(self):
        self.assertEqual("held! failed", run(state="held", reason="failed").shown)
        self.assertEqual("held: asks", run(state="held", reason="asks").shown)
        self.assertEqual("#e06c75", colour_of(run(state="held", reason="failed").shown))
        self.assertEqual("#e5c07b", colour_of(run(state="held", reason="asks").shown))
        self.assertEqual("#e5c07b", colour_of(run(state="held", reason="talk").shown))
        self.assertIsNone(colour_of(run().shown))

    def test_the_board_gives_the_same_colours(self):
        self.assertEqual("red", boardview.colour(run(state="held", reason="failed")))
        self.assertEqual("yellow", boardview.colour(run(state="held", reason="gate")))
        self.assertEqual("yellow", boardview.colour(run(state="held", reason="queued")))
        self.assertEqual("green", boardview.colour(run()))
        for word, reason in REASONS.items():
            with self.subTest(word=word):
                held = run(state="held", reason=word)
                self.assertEqual("red" if reason.type == "failure" else "yellow", boardview.colour(held))
                self.assertEqual(f"held{'!' if reason.type == 'failure' else ':'} {word}", held.shown)

    def test_the_detail_view_shows_held_the_word_and_the_detail_for_every_stop(self):
        for word, reason in REASONS.items():
            if reason.type == "talk":
                shown = boardview.drill(run(state="held", reason=word, detail="Your turn."), [], "T", "", "/f", 200)
                self.assertIn(("held", "on-yellow"), [(span.text.strip(), span.style) for line in shown for span in line.spans])
                self.assertIn((f"{word}: Your turn.", "yellow"), [(line.text, line.style) for line in shown])
            if reason.type in ("talk", "working"):
                continue
            for report in ("", "## Needs you\n\n- Pick a table.\n"):
                with self.subTest(word=word, report=bool(report)):
                    lines = boardview.drill(run(state="held", reason=word, detail=f"Stopped for {word}."), [], "T", "", "/f", 200, stopped=("plan.md", report))
                    head = next(line for line in lines if line.text.startswith("▌ Needs you"))
                    self.assertEqual(f"▌ Needs you: held, {word}", head.text)
                    self.assertEqual("red" if reason.type == "failure" else "yellow", head.style)
                    self.assertIn(f"Stopped for {word}.", "\n".join(line.text for line in lines))

    def test_the_log_shows_held_the_word_and_the_detail_for_every_stop(self):
        for word, reason in REASONS.items():
            with self.subTest(word=word):
                event = {"type": "held", "at": "2026-12-21T10:00:00", "repo": "r", "key": "1", "step": "plan", "reason": word, "detail": f"Stopped for {word}."}
                line = boardview.recent([event], 12)[0]
                self.assertIn(f"held plan, {word}: Stopped for {word}.", line.text)
                self.assertEqual({"failure": "red", "working": "dim"}.get(reason.type, "yellow"), line.spans[0].style)

    def test_the_row_shows_held_the_word_and_the_detail_for_every_stop(self):
        for word, reason in REASONS.items():
            if reason.type == "working":
                continue
            held = run(state="held", reason=word, detail=f"Stopped for {word}.\nMore.")
            for lines in (boardview.deliveries([held], [], lambda r: "T", 200), boardview.now_view([held], [], lambda pr: None, lambda r: "T", [], [], 0.0, 200)):
                with self.subTest(word=word):
                    row = next(line for line in lines if line.run)
                    self.assertIn(f"{word}: Stopped for {word}.", row.text)
                    self.assertNotIn("More.", row.text)
                    self.assertIn(("held", "red" if reason.type == "failure" else "yellow"), [(span.text.strip(), span.style) for span in row.spans])

    def test_the_board_shows_the_detail_as_it_was_stored(self):
        held = run(state="held", reason="login", detail="the gh token has expired")
        row = next(line for line in boardview.deliveries([held], [], lambda r: "T", 200) if line.run)
        self.assertIn("login: the gh token has expired ", row.text + " ")
        shown = "\n".join(line.text for line in boardview.drill(held, [], "T", "", "/f", 200))
        self.assertIn("the gh token has expired", shown)
        self.assertNotIn("The gh token", shown)
        event = {"type": "held", "at": "2026-12-21T10:00:00", "repo": "r", "key": "1", "step": "plan", "reason": "login", "detail": "the gh token has expired"}
        logged = "\n".join(line.text for line in boardview.recent([event], 12))
        self.assertIn("the gh token has expired", logged)
        self.assertNotIn("The gh token", logged)

    def test_a_pr_shows_held_the_word_and_the_detail_for_every_stop(self):
        pr = {"repo": "r", "number": 1, "title": "T", "url": "u", "mine": True, "state": "draft", "checks": "", "move": "you", "beaten": False}
        for word, reason in REASONS.items():
            if reason.type == "working":
                continue
            with self.subTest(word=word):
                lines = boardview.pull_story(pr, run(state="held", reason=word, detail=f"Stopped for {word}."), "", "", "", [], 200)
                text = "\n".join(line.text for line in lines)
                self.assertIn(word, text)
                self.assertIn(f"Stopped for {word}.", text)
                self.assertIn("red" if reason.type == "failure" else "yellow", [span.style for line in lines for span in line.spans if word in span.text])

    def test_an_analysis_gate_and_a_wait_on_data_say_held_too(self):
        analysis = Run(repo="r", key="2", repo_path="/", base="main", pipeline={"name": "analysis", "steps": [{"id": "report", "kind": "gate"}]}, state="held", reason="gate", detail="Read the report.")
        data = run(state="held", reason="release", detail="Release steps to do.", on_data=True, pr="u")
        for held in (analysis, data):
            with self.subTest(key=held.key):
                row = next(line for line in boardview.deliveries([held], [], lambda r: "T", 200) if line.run)
                self.assertIn(("held", "yellow"), [(span.text.strip(), span.style) for span in row.spans])
                self.assertIn(f"{held.reason}: {held.detail}", row.text)

    def test_a_backlog_card_shows_held_the_word_and_the_detail_for_every_stop(self):
        snapshot = {"repos": {"r": {"error": "", "items": [{"key": "1", "title": "T", "url": "", "column": "new"}]}}}
        for word, reason in REASONS.items():
            if reason.type == "working":
                continue
            held = run(state="held", reason=word, detail=f"Stopped for {word}.", preparing=True)
            for width in (60, 400):
                with self.subTest(word=word, width=width):
                    lines = boardview.backlog(snapshot, {}, lambda repo, key: False, width, preparing={"r/1": held})
                    colour = "red" if reason.type == "failure" else "yellow"
                    spans = [(span.text.strip(), span.style) for line in lines for span in line.spans]
                    self.assertTrue(any("held" in text and style == colour for text, style in spans), spans)
                    self.assertTrue(any(f"{word}: Stopped for {word}." in text and style == colour for text, style in spans), spans)

    def test_an_analysis_gate_keeps_its_turn_with_the_reviews(self):
        analysis = Run(repo="r", key="2", repo_path="/", base="main", pipeline={"name": "analysis", "steps": [{"id": "report", "kind": "gate"}]}, state="held", reason="gate")
        self.assertEqual(boardview.rank("review"), boardview.place(analysis))
        self.assertEqual(boardview.rank("held"), boardview.place(run(state="held", reason="asks")))

    def test_a_failure_comes_before_a_planned_hold(self):
        runs = [run(state="done"), run(), run(state="held", reason="asks"), run(state="held", reason="failed")]
        self.assertEqual(["failed", "asks", "", ""], [r.reason for r in sorted(runs, key=boardview.order)])


class Snooze(unittest.TestCase):
    def test_a_new_question_from_the_same_step_wakes_a_snooze(self):
        asked = run(state="held", reason="asks", detail="plan asks: Which table?")
        again = run(state="held", reason="asks", detail="plan asks: Which column?")
        entry = {"until": 0.0, "change": boardview.change_of(asked)}
        self.assertTrue(settle.asleep(entry, boardview.change_of(asked), 0.0))
        self.assertFalse(settle.asleep(entry, boardview.change_of(again), 0.0))

    def test_a_new_reason_word_wakes_it_too(self):
        entry = {"until": 0.0, "change": boardview.change_of(run(state="held", reason="gate", detail="x"))}
        self.assertFalse(settle.asleep(entry, boardview.change_of(run(state="held", reason="budget", detail="x")), 0.0))


class Names(unittest.TestCase):
    def test_no_name_in_the_code_says_park(self):
        found = []
        for path in CODE.glob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                name = getattr(node, "name", None) or getattr(node, "id", None) or getattr(node, "attr", None) or getattr(node, "arg", None)
                if isinstance(name, str) and re.search("park", name, re.I):
                    found.append(f"{path.name}:{node.lineno} {name}")
        self.assertEqual([], found)

    def test_every_word_has_a_line_in_the_reference(self):
        page = (HERE.parents[2] / "docs" / "reference" / "workflow.md").read_text(encoding="utf-8")
        self.assertEqual([], [word for word in REASONS if f"| `{word}` |" not in page])


if __name__ == "__main__":
    unittest.main()
