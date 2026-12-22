import isolation  # noqa: F401
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.card import parse  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.merging import asked_again  # noqa: E402
from workshop.launch import bad_prose_skill  # noqa: E402
from workshop.pipeline import PROSE_SKILLS, contract_text, load, prose_skill  # noqa: E402
from workshop.store import Run, Store  # noqa: E402
from fakes import FakeSource, FakeThrottle, FakeTools  # noqa: E402

GOOD = "Ask: Store widgets in the existing table?\nWhy now: The ticket names two places to store widgets.\nWhy now: Only one of them exists today.\nOption 1: Use the existing table. No migration, but two kinds of row share it.\nOption 2: Add a new table. Cleaner, but it needs a migration first.\nRecommendation: 1, as nothing else reads that table yet.\n"
LONG = "word " * 30


class Prompts(unittest.TestCase):
    def test_no_prompt_asks_for_the_old_five_lines(self):
        for path in sorted((Path(__file__).resolve().parents[1] / "workshop" / "prompts").glob("*.md")):
            text = path.read_text(encoding="utf-8")
            for old in ("What:", "Background:", "Bottom line:"):
                self.assertNotIn(old, text, f"{path.name} still asks for {old}")

    def test_each_prompt_names_the_prose_skill_by_default_and_by_choice(self):
        for name in ("decision.md", "asking.md", "reply-pr.md", "pr-text.md"):
            text = contract_text(name)
            self.assertIn("`say-less:prose`", text, name)
            self.assertIn("write short, plain sentences and say so in your report", text, name)
            self.assertNotIn("{prose_skill}", text, name)
            with mock.patch.dict(PROSE_SKILLS, {"": "mine:style"}):
                self.assertIn("`mine:style`", contract_text(name), name)
                self.assertNotIn("say-less:prose", contract_text(name), name)

    def test_a_repos_prose_skill_beats_the_top_levels_and_that_beats_the_default(self):
        self.assertEqual(prose_skill("a"), "say-less:prose")
        with mock.patch.dict(PROSE_SKILLS, {"": "top:x", "a": "repo:y"}):
            self.assertEqual((prose_skill("a"), prose_skill("b"), prose_skill()), ("repo:y", "top:x", "top:x"))

    def test_an_empty_or_non_string_prose_skill_is_refused(self):
        self.assertFalse(bad_prose_skill({"prose_skill": "a:b", "repos": {"r": {}}}))
        for cfg in ({"prose_skill": ""}, {"prose_skill": " "}, {"prose_skill": 3}, {"repos": {"r": {"prose_skill": ""}}}):
            self.assertTrue(bad_prose_skill(cfg), cfg)

    def test_what_a_stopping_step_is_told_names_every_line_and_both_limits(self):
        for name in ("decision.md", "asking.md"):
            text = contract_text(name)
            for part in ("Ask:", "Why now:", "Option 1:", "Option 3:", "Recommendation:", "15 words", "20 words"):
                self.assertIn(part, text, f"{name} lacks {part}")
        for name in ("decision.md", "asking.md", "reply-pr.md"):
            text = contract_text(name)
            for part in ("one issue", "its gain and its cost", "three real choices", "what you checked to back it"):
                self.assertIn(part, text, f"{name} lacks {part}")


class Parser(unittest.TestCase):
    def broken(self, text, words=True):
        return parse(text, words)[2]

    def test_a_good_card_has_no_problems(self):
        overview, cards, problems = parse(GOOD)
        self.assertEqual((problems, len(cards), cards[0].picked(), cards[0].reason()), ([], 1, 1, "as nothing else reads that table yet."))

    def test_each_limit_is_named_when_broken(self):
        cases = {
            "Ask": GOOD.replace("Ask: Store widgets in the existing table?\n", ""),
            "Ask words": GOOD.replace("existing table?", LONG),
            "Why now missing": "\n".join(line for line in GOOD.splitlines() if not line.startswith("Why now")),
            "Why now many": GOOD + "Why now: One.\nWhy now: Two.\n",
            "Option missing": "\n".join(line for line in GOOD.splitlines() if not line.startswith("Option")),
            "Option many": GOOD + "Option 3: Three.\nOption 4: Four.\n",
            "Option words": GOOD.replace("Add a new table.", LONG),
            "Recommendation names none": GOOD.replace("Recommendation: 1,", "Recommendation: 3,"),
            "Recommendation words": GOOD.replace("as nothing else", LONG),
        }
        for name, text in cases.items():
            self.assertEqual(len(self.broken(text)), 1, f"{name}: {self.broken(text)}")

    def test_a_second_ask_starts_the_next_card(self):
        overview, cards, problems = parse("Overview: Two calls\n" + GOOD + GOOD)
        self.assertEqual((overview, len(cards), problems), ("Two calls", 2, []))

    def test_a_card_workshop_writes_may_run_long(self):
        text = GOOD.replace("Only one", LONG)
        self.assertTrue(self.broken(text))
        self.assertEqual(self.broken(text, words=False), [])

    def test_the_old_five_lines_do_not_parse(self):
        self.assertTrue(self.broken("What: A\nWhy: B\nBackground: C\nBottom line: D\nAsk: E?\n"))

    def test_the_two_questions_workshop_writes_parse(self):
        run = Run(repo="r", key="1", repo_path="/", base="main", pipeline={"name": "x", "steps": []}, pr="https://github.com/o/r/pull/9")
        text = asked_again(run, {run.pr: "abcdef123"}, {run.pr: "1111111"}, ["#8", "#7"], ["#6 refused " + LONG])
        cards = parse(text, words=False)
        self.assertEqual((cards[2], len(cards[1][0].why_now), cards[1][0].picked()), ([], 2, 1))


class Sending(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.tools, self.source = FakeTools(self.root), FakeSource()
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: self.source, FakeThrottle(), clock=lambda: 1000.0)

    def asked(self, text):
        run = self.engine.start("r", "7", self.root, "main", load("gated"), self.source)
        (self.engine.store.files(run) / "ask.md").write_text(text)
        self.tools.statuses[run.agent] = "idle"
        return run

    def test_a_broken_ask_goes_back_once_and_names_each_fault(self):
        run = self.asked(GOOD.replace("Ask: Store widgets in the existing table?\n", "").replace("as nothing else", LONG))
        run = self.engine.advance(run)
        self.assertEqual(run.status, "running")
        told = self.tools.prompts[-1][1]
        self.assertIn("`Ask:`", told)
        self.assertIn("`Recommendation:`", told)

    def test_a_second_broken_card_waits_for_the_person(self):
        run = self.asked("Which one?\n")
        run = self.engine.advance(run)
        self.assertEqual(run.status, "running")
        self.tools.statuses[run.agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(run.status, "waiting")

    def test_a_good_card_waits_with_no_send_back(self):
        run = self.engine.advance(self.asked(GOOD))
        self.assertEqual(run.status, "waiting")
        self.assertNotIn("breaks these limits", " ".join(p[1] for p in self.tools.prompts))

    def test_a_gate_report_with_a_broken_card_goes_back_once_then_passes(self):
        run = self.engine.start("r", "7", self.root, "main", load("gated"), self.source)
        report = self.engine.store.files(run) / "tasks.md"
        report.write_text("## Decision\n\nWhat: A\nAsk: B?\n\nVERDICT: READY\n")
        self.tools.statuses[run.agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual((run.status, run.current["id"]), ("running", "tasks"))
        self.assertIn("breaks these limits", self.tools.prompts[-1][1])
        report.write_text(f"## Decision\n\n{GOOD}\nVERDICT: READY\n")
        self.tools.statuses[run.agent] = "idle"
        self.assertEqual(self.engine.advance(run).current["id"], "approve")

    def test_a_gate_report_with_a_good_card_goes_straight_on(self):
        run = self.engine.start("r", "7", self.root, "main", load("gated"), self.source)
        (self.engine.store.files(run) / "tasks.md").write_text(f"## Decision\n\n{GOOD}\nVERDICT: READY\n")
        self.tools.statuses[run.agent] = "idle"
        self.assertEqual(self.engine.advance(run).current["id"], "approve")
