"""A pick of the option the plan is built on starts the build: features/gate_pick.md."""

import isolation  # noqa: F401
import json
import random
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_engine_dropping as dropping  # noqa: E402
from workshop import answers, stopcards  # noqa: E402
from workshop.board import Board  # noqa: E402
from workshop.card import EFFECTS, bare, parse  # noqa: E402
from workshop.features import asks, gate_pick, question_guard  # noqa: E402
from workshop.features.versions import _added  # noqa: E402
from workshop.pipeline import contract_text, load  # noqa: E402
from workshop.shell import ToolError  # noqa: E402

STEPS = [{"id": "tasks", "kind": "agent", "prompt": "tasks.md"}, {"id": "approve", "kind": "gate", "report": "tasks", "go": "Start building", "then": {"REJECTED": {"goto": "tasks", "max": 9}}}, {"id": "build", "kind": "agent", "prompt": "build.md"}]
STARTS, BACK = " (starts the build)", " (sends the plan back)"
IF_ALL = " (starts the build if the other picks fit too)"


def card(ask="Which table?", options=("Use the old one. Quick, but mixed.", "Add a table. Clean, but slower."), built="Built on: 1", pick=1, fixes=""):
    lines = [f"Ask: {ask}", "Why now: Two could hold it.", *(f"Option {n}: {words}" for n, words in enumerate(options, 1)), fixes, built, f"Recommendation: {pick}, it holds the rows." if pick else ""]
    return "\n".join(line for line in lines if line)


def report(*cards):
    return "\n".join(["## Decision", *cards, "", "VERDICT: READY", ""])


SECOND = card("Keep the name?", ("Keep it. No work.", "Change it. Clearer."))


class Gate(dropping.Case):
    """A run on the test engine, stopped at the gate of its plan. What the board or `decide` sends goes to that engine."""

    def setUp(self):
        super().setUp()
        self.cfg = {"repos": {"r": {"path": str(self.root)}}}
        self.sent = []
        self.engine.dispatch, self.engine.via, self.engine.environ = self.act, "", {}

    def waits(self, *cards, key="7", steps=STEPS, **fields):
        run = self.engine.advance(self.engine.start("r", key, self.root, "main", {"name": "x", "steps": json.loads(json.dumps(steps))}, self.source, **fields))
        return self.planned(run, *cards)

    def planned(self, run, *cards):
        (self.engine.store.files(run) / "tasks.md").write_text(report(*cards), encoding="utf-8")
        self.tools.statuses[run.agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.current["id"]), ("wait", "approve"), run.reason)
        return run

    def act(self, command, ref, *words, still=None):
        self.sent.append((command, ref, *words))
        run = self.engine.store.find(ref)
        if command == "approve":
            gate_pick.approve(self.engine, self.cfg, run, " ".join(words))
        else:
            self.engine.send_to(run, *words)
        return 0

    def board(self, run, *picks):
        """Picks the row that starts with these words on each card, and gives what the board sends."""
        board, sent = Board(self.engine, self.cfg, lambda: 1000.0), []
        board.send = lambda *args, **_: sent.append(args)
        board.begin_series(run)
        for pick in picks:
            board.choice = next(at for at, (label, _, _) in enumerate(board.asking.options) if label.startswith(pick))
            board.press(10)
        self.assertEqual(len(sent), 1, sent)
        return sent[0]

    def found(self):
        return next(one for one in asks.listing(self.engine, self.cfg) if one.kind == "gate")

    def decide(self, choice):
        return asks.decide(self.engine, self.cfg, str(self.found().number), choice)

    def labels(self, run):
        return [[label for label, _, _ in one.options] for one in stopcards.cards(self.engine, run)]

    def now(self):
        run = self.engine.store.find("r/7")
        return run.stands, run.current["id"]

    def answers(self, run):
        path = self.engine.store.files(run) / "answers.md"
        return path.read_text(encoding="utf-8") if path.exists() else ""


class OneCard(Gate):
    def test_the_built_on_option_starts_the_build_on_the_board_and_by_number(self):
        for way in (lambda run: self.act(*self.board(run, "Use the old one")), lambda run: self.decide("1"), lambda run: self.decide("yes")):
            self.setUp()
            run = self.waits(card())
            way(run)
            self.assertEqual(self.sent, [("approve", "r/7", "Use the old one. Quick, but mixed.")])
            self.assertEqual(self.now(), ("working", "build"))
            kinds = [e["type"] for e in self.engine.store.events(run)]
            self.assertEqual((kinds.count("approved"), kinds.count("rejected")), (1, 0))

    def test_any_other_option_sends_the_plan_back_with_its_words(self):
        for way in (lambda run: self.act(*self.board(run, "Add a table")), lambda run: self.decide("2")):
            self.setUp()
            run = self.waits(card())
            way(run)
            self.assertEqual(self.sent, [("send-to", "r/7", "tasks", "Add a table. Clean, but slower.")])
            self.assertEqual(self.now(), ("working", "tasks"))
            self.assertEqual(self.answers(run), "")

    def test_yes_sends_back_where_the_recommended_option_is_another(self):
        self.waits(card(pick=2))
        self.decide("yes")
        self.assertEqual(self.sent, [("send-to", "r/7", "tasks", "Add a table. Clean, but slower.")])

    def test_each_label_says_what_the_pick_does_and_decide_takes_it(self):
        run = self.waits(card())
        self.assertEqual(self.labels(run)[0][:2], ["Use the old one. Quick, but mixed." + STARTS + " (recommended)", "Add a table. Clean, but slower." + BACK])
        self.assertIn("1. Use the old one. Quick, but mixed." + STARTS, asks.text_of(self.found()))
        self.assertEqual([one["text"] for one in self.found().entry()["options"]][:2], ["Use the old one. Quick, but mixed." + STARTS, "Add a table. Clean, but slower." + BACK])
        self.decide("Add a table. Clean, but slower." + BACK)
        self.assertEqual(self.sent, [("send-to", "r/7", "tasks", "Add a table. Clean, but slower.")])

    def test_the_decided_event_holds_the_words_alone(self):
        for choice, words in (("1", "Use the old one. Quick, but mixed."), ("2", "Add a table. Clean, but slower.")):
            self.setUp()
            self.waits(card())
            self.decide(choice)
            self.assertEqual([e["choice"] for e in self.engine.store.history() if e["type"] == "decided"], [words])

    def test_a_line_that_names_no_one_option_counts_as_none(self):
        plain = self.labels(self.waits(card(built="")))
        for built in ("Built on:", "Built on: 1, 2", "Built on: one", "Built on: 3", "Built on: 0", "Built on: ²", "Built on: 1\nBuilt on: 2"):
            with self.subTest(built):
                self.setUp()
                run = self.waits(card(built=built))  # it reaches the gate, so the agent isn't asked to write it again
                self.assertEqual(self.labels(run), plain)
                self.assertEqual(self.board(run, "Use the old one"), ("send-to", "r/7", "tasks", "Use the old one. Quick, but mixed."))

    def test_the_row_that_accepts_the_plan_sends_no_words(self):
        run = self.waits(card())
        self.assertEqual([row for row in stopcards.cards(self.engine, run)[0].options if row[0].startswith("Start building")][0][1:], ("approve", ""))
        self.act("approve", "r/7")
        self.assertEqual((self.now(), self.answers(run)), (("working", "build"), ""))


class Sets(Gate):
    def test_the_build_starts_only_where_each_pick_is_the_built_on_one(self):
        both = "Which table? Use the old one. Quick, but mixed.\nKeep the name? Keep it. No work."
        mixed = "Which table? Use the old one. Quick, but mixed.\nKeep the name? Change it. Clearer."
        for picks, want in ((("Use", "Keep"), ("approve", "r/7", both)), (("Agree", "Keep"), ("approve", "r/7", both)), (("Agree", "Agree"), ("approve", "r/7", both)), (("Use", "Change"), ("send-to", "r/7", "tasks", mixed)), (("Agree", "Change"), ("send-to", "r/7", "tasks", mixed))):
            with self.subTest(picks):
                self.setUp()
                run = self.waits(card(), SECOND)
                self.assertEqual(self.board(run, *picks), want)
                self.act(*want)
                self.assertEqual(self.now(), ("working", "build" if want[0] == "approve" else "tasks"))

    def test_yes_starts_the_build_only_where_each_recommended_option_is_the_built_on_one(self):
        for pick, step in ((1, "build"), (2, "tasks")):
            self.setUp()
            self.waits(card(), SECOND.replace("Recommendation: 1", f"Recommendation: {pick}"))
            self.decide("yes")
            self.assertEqual(self.now(), ("working", step))

    def test_the_labels_of_a_set_say_the_other_picks_count(self):
        run = self.waits(card(), SECOND)
        self.assertEqual(self.labels(run)[0], ["Use the old one. Quick, but mixed." + IF_ALL + " (recommended)", "Add a table. Clean, but slower." + BACK, "Agree"])
        self.assertIn("Agree picks option 1, which the plan is built on.", stopcards.cards(self.engine, run)[0].context)

    def test_one_card_with_no_line_leaves_the_whole_set_as_it_was(self):
        run = self.waits(card(), SECOND.replace("Built on: 1\n", ""))
        self.assertEqual(self.labels(run)[0], ["Use the old one. Quick, but mixed. (recommended)", "Add a table. Clean, but slower.", "Agree"])
        self.assertEqual(self.board(run, "Use", "Keep")[0], "send-to")
        self.assertEqual(self.board(run, "Agree", "Agree"), ("approve", "r/7"))


class Next(Gate):
    def test_the_next_agent_gets_the_answer(self):
        run = self.waits(card(), SECOND)
        self.act(*self.board(run, "Agree", "Keep"))
        self.assertEqual(self.answers(run), "Q: Which table?\n\nA: Use the old one. Quick, but mixed.\n\nQ: Keep the name?\n\nA: Keep it. No work.\n\n")
        prompt = (self.engine.store.files(run) / "prompt-build-1.md").read_text(encoding="utf-8")
        self.assertIn(f"{self.engine.store.files(run)}/answers.md", prompt)
        self.assertIn("An answer there to a question on the card of the plan is settled", prompt)

    def test_the_test_writer_and_the_builder_of_a_rework_are_told_too(self):
        for name in ("acceptance-tests.md", "build.md", "reply-rework.md"):
            self.assertRegex(contract_text(name), r"An answer there to (a|the) question on the card of the plan is settled")

    def test_the_log_keeps_each_question_with_the_words_picked(self):
        run = self.waits(card(), SECOND)
        self.act(*self.board(run, "Agree", "Keep"))
        kept = [(e["act"], e["question"], e["answer"], e["by"]) for e in answers.entries(self.engine.store)]
        self.assertEqual(kept, [("approve", "Which table?", "Use the old one. Quick, but mixed.", "person"), ("approve", "Keep the name?", "Keep it. No work.", "person")])
        self.assertEqual([e["what"] for e in self.engine.store.events(run) if e["type"] == "intervened"], ["approve"])

    def test_killed_after_the_save_the_same_pick_starts_one_build_with_one_answer(self):
        run = self.waits(card())
        real = self.engine.store.event

        def killed(run, kind, **fields):
            if kind == "step":
                raise KeyboardInterrupt
            return real(run, kind, **fields)

        with mock.patch.object(self.engine.store, "event", killed), self.assertRaises(KeyboardInterrupt):
            self.act("approve", "r/7", "Use the old one. Quick, but mixed.")
        self.assertIn("A: Use the old one.", self.answers(run))
        self.assertEqual(self.now(), ("wait", "approve"))
        self.decide("1")
        self.assertEqual(self.now(), ("working", "build"))
        self.assertEqual(self.answers(run).count("Q: Which table?"), 1)
        self.assertEqual([e["type"] for e in self.engine.store.events(run)].count("approved"), 1)

    def test_a_second_send_changes_nothing(self):
        run = self.waits(card())
        number = str(self.found().number)
        self.decide("1")
        before = (self.answers(run), self.engine.store.path("r", "7").read_text(encoding="utf-8"))
        with self.assertRaisesRegex(KeyError, "isn't at a gate"):
            self.act("approve", "r/7", "Use the old one. Quick, but mixed.")
        with self.assertRaisesRegex(ToolError, f"Decision {number} is gone"):
            asks.decide(self.engine, self.cfg, number, "1")
        self.assertEqual((self.answers(run), self.engine.store.path("r", "7").read_text(encoding="utf-8")), before)

    def test_a_pick_on_a_plan_written_again_starts_no_build(self):
        run = self.waits(card())
        old = str(self.found().number)
        self.act("send-to", "r/7", "tasks", "Think again.")
        run = self.planned(self.engine.store.find("r/7"), card("Which index?", ("Use a tree. Fast.", "Use none. Slow.")))
        with self.assertRaisesRegex(KeyError, "isn't built on that answer, so nothing was approved"):
            self.act("approve", "r/7", "Use the old one. Quick, but mixed.")
        self.assertEqual((self.now(), self.answers(run)), (("wait", "approve"), ""))
        with self.assertRaisesRegex(ToolError, "is gone"):
            asks.decide(self.engine, self.cfg, old, "1")


class Prompts(Gate):
    def prompt(self, steps, name="tasks", **fields):
        run = self.engine.advance(self.engine.start("r", "7", self.root, "main", {"name": "x", "steps": steps}, self.source, **fields))
        return (self.engine.store.files(run) / f"prompt-{name}-1.md").read_text(encoding="utf-8")

    def test_only_a_step_whose_report_goes_to_a_gate_is_told_of_the_line(self):
        told = contract_text("built-on.md").strip()
        self.assertEqual(self.prompt(STEPS).count(told), 1)
        for gate in (None, {"id": "release", "kind": "gate", "report": "tasks"}):
            self.setUp()
            self.assertNotIn(told, self.prompt([STEPS[0], *([gate] if gate else []), STEPS[2]]))
        self.setUp()
        self.assertNotIn(told, self.prompt([STEPS[2]], "build"))

    def test_the_rework_prompts_ask_for_it(self):
        for name in ("reply-pr.md", "reply-replan.md"):
            self.assertRegex(contract_text(name), r"`Built on:.*plan needs no more work if the author picks")

    def test_the_line_counts_in_the_version_of_a_pipeline_with_such_a_gate(self):
        self.assertIn("built-on.md", _added(load("gated"), "", {}))
        self.assertNotIn("built-on.md", _added(load("ticket"), "", {}))


# The named rules, each on many made cards from a fixed seed

WORDS = ("Keep", "Split", "the table", "a name", "both", "Drop", "rows", "in one go", "Rīga's", "2")


def made(rng, usable=None):
    """A set of cards, and for each the number its line names, or None where no option fits it."""
    texts, built = [], []
    for n in range(rng.randint(1, 3)):
        options = [f"{' '.join(rng.sample(WORDS, 2))} {at}{rng.choice(('. Quick, but mixed.', '', ': one more round'))}" for at in range(1, rng.randint(1, 3) + 1)]
        good = rng.random() < 0.8 if usable is None else usable
        number = rng.randint(1, len(options)) if good else None
        line = f"Built on: {number}" if good else rng.choice(("", "Built on:", "Built on: 9", "Built on: 1, 2", "Built on: none"))
        texts.append(card(f"Question {n}?", options, line, rng.randint(1, len(options)), rng.choice(("", "Fixes: 1", "Fixes: 1, 2"))))
        built.append(number)
    return texts, built


def old_rows(found, options, command, rework):
    """What `card_asks` gave before a card could name the option its plan is built on."""
    rows = []
    for one in found:
        first = one.picked()
        ordered = sorted(one.options, key=lambda option: option[0] != first)
        yes = first if rework and len(found) == 1 and first in one.fixes else None
        mine = [(f"{words} (recommended)" if first and i == 0 else words, *(("approve", "") if number == yes else (command, words))) for i, (number, words) in enumerate(ordered)]
        rows.append((*mine, *(options if len(found) == 1 else (("Agree", options[0][1], options[0][2]),))))
    return rows


def old_click(asked, chosen, change):
    """What the question box and a yes to a set sent before that."""
    if len(chosen) == 1:
        return chosen[0][1:]
    notes = [f"{ask} {words}" for ask, (_, _, words) in zip(asked, chosen) if words]
    return (change, "\n".join(notes)) if notes else (chosen[0][1], "")


class Rules(Gate):
    def set_up(self, run, texts):
        (self.engine.store.files(run) / "tasks.md").write_text(report(*texts), encoding="utf-8")
        return parse(report(*texts))[1]

    def clicked(self, run, shown):
        one = question_guard.gate_row(self.engine, run)
        boxes = [{"stop": one.ident, "card": question_guard.card_hash(one)}] * len(shown)
        found = question_guard.gate_click(self.engine, "r/7", boxes, shown)
        return found["command"], found["words"]

    def decided(self, choice):
        """What `decide` would send, as a command and its words."""
        sent = []
        with mock.patch.object(self.engine, "dispatch", lambda *args, still: sent.append(args) or 0):
            self.decide(choice)
        [(command, _, *words)] = sent
        return (command, "".join(words)) if command == "approve" else (f"{command} {words[0]}", words[1])

    def test_the_build_starts_only_where_each_pick_is_the_built_on_option(self):
        rng, run, seen = random.Random(1193), self.waits(card()), set()
        for _ in range(150):
            texts, built = made(rng)
            found = self.set_up(run, texts)
            picks = [rng.choice([n for n, _ in one.options]) if rng.random() < 0.5 or not number else number for one, number in zip(found, built)]
            words = [dict(one.options)[pick] for one, pick in zip(found, picks)]
            fits = None not in built and picks == built
            seen.add((fits, len(found) > 1))
            self.assertEqual(self.board(run, *words)[0] == "approve", fits, (texts, picks))
            self.assertEqual(self.clicked(run, words)[0] == "approve", fits, (texts, picks))
            agreed = fits if len(found) == 1 else None not in built and [one.picked() for one in found] == built
            self.assertEqual(self.decided("yes" if len(found) > 1 else str(picks[0]))[0] == "approve", agreed, texts)
        self.assertEqual(len(seen), 4)

    def test_each_label_typed_at_decide_gives_its_own_option(self):
        rng, run = random.Random(1193), self.waits(card())
        for _ in range(200):
            self.set_up(run, [made(rng)[0][0]])
            one = self.found()
            for number, (label, _, words) in zip(stopcards.numbered(one.cards[0]), one.cards[0].options):
                for typed in {label, label.replace(" (recommended)", ""), bare(label), bare(label).upper()} if words else ():
                    self.assertEqual(asks.spelled(one, typed), str(number), (typed, one.cards[0].options))

    def test_cards_with_no_usable_line_give_the_rows_of_the_old_code(self):
        rng, run = random.Random(1193), self.waits(card())
        for _ in range(200):
            texts, _ = made(rng, usable=False)
            found, rework = self.set_up(run, texts), rng.random() < 0.5
            patch = mock.patch.object(stopcards, "at_rework_gate", return_value=rework)
            patch.start()
            self.addCleanup(patch.stop)
            cards = stopcards.cards(self.engine, run)
            wanted = old_rows(found, [("Start building", "approve", "")], "send-to tasks", rework)
            self.assertEqual([one.options[: len(rows)] for one, rows in zip(cards, wanted)], wanted)
            self.assertFalse(any(effect in label for one in cards for label, _, _ in one.options for effect in EFFECTS))
            chosen = [rng.choice(rows) for rows in wanted]
            sent = old_click([one.ask for one in found], chosen, "send-to tasks")
            self.assertEqual(self.clicked(run, [words or label for label, _, words in chosen]), sent)
            if len(found) > 1:
                self.assertEqual(self.decided("yes"), old_click([one.ask for one in found], [rows[0] for rows in wanted], "send-to tasks"))


if __name__ == "__main__":
    unittest.main()
