"""`approve` and `send-to` settle each gate, and `answer` settles none: docs/reference/commands.md, Answering a stop."""

import isolation  # noqa: F401
import json
import random
import re
import shlex
import unittest
from dataclasses import asdict

import test_send_to
from workshop import stops
from workshop.engine_base import DATA_WAIT, PLACES, SWEEPS
from workshop.features import asks, question_guard
from workshop.stopcards import cards
from test_retry_hooks_person import BOARD, TERMINAL

URL = "https://github.com/o/r/pull/9"
PROPOSALS = [{"action": "skip", "why": "Nothing to do."}, {"action": "close", "key": "DE-9", "title": "Old one", "why": "It is done."}]
REPORT = "## Summary\n\nIt is slow.\n\n## Where this goes\n\n- wiki: Eng\n\nVERDICT: READY\n"
AFTER = {"kind": "gate", "stage": "Deploy", "go": "They're done", "change": "Say what went wrong"}
YES = {"proposal": "Fine", "release": "They're done", "after-merge-by-hand": "They're done", "analysis": "Post it", "own": "Start building", "plan": "Start building", "push": "Push it"}
OPEN = ("proposal", "release", "after-merge-by-hand", "own")
WORDS = ("n", "N", " n ", "Split it", "It's \"wrong\"", "no", "Fix `a.py`\nthen $HOME", "Rīga", "yes", "3")


def old_answer(engine, run, text):
    """A copy of what `workshop answer` did at a gate that names no step."""
    said = text.strip().lower()
    if run.current["kind"] == "gate" and said == DATA_WAIT.lower():
        return engine.wait_on_data(run)
    command, words = next(((command, words) for label, command, words in engine.choices(run)[0] if label.strip().lower() == said), ("answer", text))
    return engine.approve(run) if command == "approve" else engine.reject(run, words)


class GateCommands(test_send_to.Sends):
    def gate(self, name):
        """A new run at this gate."""
        self.setUp()
        self.engine.publishers["wiki"] = {"name": "wiki", "command": "true"}
        if name == "proposal":
            run = self.at("decide", "wait", "sweep-docs", reason="1 of 2: Fine?", sweeping="docs")
            (self.kept() / "proposals.json").write_text(json.dumps(PROPOSALS), encoding="utf-8")
            (self.kept() / "sweep.md").write_text("Swept.\n", encoding="utf-8")
        elif name == "analysis":
            run = self.at("approve", "wait", "analysis", reason="Post it?")
            (self.kept() / "report.md").write_text(REPORT, encoding="utf-8")
        elif name == "push":
            run = self.at("ci", "wait", "ticket", reason="Push the fix?", pr=URL)
        else:
            run = self.at("approve", "wait", "gated", reason="Accept it?")
            if name == "own":
                run.current.pop("then")
            elif name != "plan":
                run.merged_by, run.deployed, run.pr = "them", "prod", URL
                run.pipeline["steps"] = [*run.pipeline["steps"][:1], AFTER | {"id": name, "report": name}]
                run.step = 1
            self.engine.save(run)
        return run

    def saved(self):
        """The run, its files and its events, with no time or temp folder in them. The `decided` event can word the choice its own way."""
        files = {path.name: path.read_text(encoding="utf-8") for path in self.kept().rglob("*") if path.is_file()}
        events = [{key: value for key, value in e.items() if key != "at"} for e in self.engine.store.history() if e["type"] != "decided"]
        return json.loads(re.sub(r'(?<=ino": )\d+|\d{4}-\d\d-\d\dT[\d:.]+Z?', "0", json.dumps([asdict(self.run_now()), files, events, self.source.reports], default=str).replace(str(self.root), "")))

    def run_now(self):
        return self.engine.store.find("repo/DE-1")

    def sends(self, *argv, code=0, **who):
        got, _, err = self.run_main(argv[0], "repo/DE-1", *argv[1:], **who or TERMINAL)
        self.assertEqual(got, code, err)
        return err

    def refused(self, *argv, **who):
        """What a refusal says, where it changed nothing."""
        before = self.all_of_it()
        err = self.sends(*argv, code=1, **who)
        self.assertEqual(self.all_of_it(), before)
        return err

    def test_the_label_of_a_yes_does_what_a_bare_approve_does(self):
        for name, label in YES.items():
            with self.subTest(name):
                self.gate(name)
                self.sends("approve")
                bare = self.saved()
                for said in (label, label.upper(), f"{label}."):
                    self.gate(name)
                    self.sends("approve", said)
                    self.assertEqual(self.saved(), bare, said)

    def test_a_note_alone_leaves_the_run_as_answer_did(self):
        dice, words = random.Random(1303), list(WORDS)
        words += [" ".join(dice.choices(("fix", "the", "table", "n", "Rīga's", '"no"', "$1", "\n", "--now"), k=dice.randint(2, 6))) for _ in range(12)]
        for name in OPEN:
            for text in words:
                with self.subTest(name=name, text=text):
                    run = self.gate(name)
                    old_answer(self.engine, run, text)
                    was = self.saved()
                    self.gate(name)
                    self.sends("send-to", text)
                    self.assertEqual(self.saved(), was)

    def test_a_note_alone_stops_the_run_at_a_gate_with_no_way_back(self):
        for name in ("own", "release", "after-merge-by-hand"):
            self.gate(name)
            self.sends("send-to", "Split it")
            self.assertEqual((self.run_now().stands, self.run_now().reason.endswith("Split it")), ("stop", True), name)

    def test_a_no_skips_a_proposal_for_good_and_other_words_guide_the_agent(self):
        for text, choice in (("n", "skip"), ("Skip it", "skip"), ("Keep it open", "guide")):
            self.gate("proposal")
            self.sends("approve")
            self.sends("send-to", text)
            self.assertEqual(self.run_now().decided, {"1": "do", "2": choice})
            self.assertEqual(self.engine.store.read(SWEEPS).get("repo/docs", {}).get("declined", []), ["Old one"] * (choice == "skip"))

    def test_a_no_at_an_analysis_and_a_plan_names_the_step(self):
        for name, step in (("analysis", "write-up"), ("plan", "tasks")):
            self.gate(name)
            self.assertIn(f"Choose from: {step}", self.refused("send-to", "Split it"))
            self.sends("send-to", step, "Split it")
            self.assertEqual((self.run_now().stands, self.run_now().current["id"]), ("working", step))

    def test_waiting_on_data_waits_however_often_it_is_sent(self):
        for name in ("release", "after-merge-by-hand"):
            self.gate(name)
            for said in (DATA_WAIT, "waiting on data", DATA_WAIT):
                self.sends("approve", said)
                run = self.run_now()
                self.assertEqual((run.stands, run.on_data, run.current["id"]), ("wait", True, name))
            self.assertEqual({(e["what"]) for e in self.engine.store.history() if e["type"] == "intervened"}, {"answer"})
            self.assertNotIn("merged", self.source.moves)
            self.refused("approve", "Wating on data")
            self.sends("approve")
            self.assertEqual((self.run_now().stands, self.run_now().on_data), ("finished", False))
        for name in ("own", "proposal", "push", "plan"):
            self.gate(name)
            self.refused("approve", DATA_WAIT)

    def test_places_go_with_approve_with_or_without_the_word(self):
        for said, kept in (("places: none", ""), ("none", ""), ("Places: wiki: Ops; wiki: Eng", "wiki: Ops\nwiki: Eng\n"), ("wiki: Ops; wiki: Eng", "wiki: Ops\nwiki: Eng\n"), ("Post it", "wiki: Eng\n")):
            with self.subTest(said):
                self.gate("analysis")
                self.sends("approve", said)
                self.assertEqual((self.kept() / PLACES).read_text(encoding="utf-8"), kept)
        self.gate("analysis")
        self.assertIn("No publisher is set up", self.refused("approve", "places: nowhere"))

    def test_words_that_are_no_yes_approve_nothing(self):
        for name in YES:
            for text in ("Split it", "Wating on data", "yes please", "n"):
                with self.subTest(name=name, text=text):
                    self.gate(name)
                    self.refused("approve", text)
        self.gate("proposal")
        self.assertIn('Run `workshop send-to repo/DE-1 "n"`', self.refused("approve", "Skip it"))

    def test_the_option_a_plan_isnt_built_on_names_the_send_to(self):
        self.gate("plan")
        card = test_send_to.CARD.format("the total", "Built on: 1\n")
        (self.kept() / "tasks.md").write_text(f"## Decision\n\n{card}\nVERDICT: READY\n", encoding="utf-8")
        err = self.refused("approve", "Keep the total, look again.")
        self.assertIn('Run `workshop send-to repo/DE-1 tasks "Keep the total, look again."`', err)
        self.assertIn("isn't built on that answer", self.refused("approve", "Something else"))
        self.assertIn('Run `workshop approve repo/DE-1 "Fix the total now."`', self.refused("send-to", "tasks", "Fix the total now."))
        self.sends("approve", "Fix the total now")
        self.assertIn("A: Fix the total now.", (self.kept() / "answers.md").read_text(encoding="utf-8"))

    def test_the_exact_words_of_a_no_never_say_the_yes_they_look_like(self):
        for no in ("Fix the total now?", "fix the total now.", "Start building."):
            with self.subTest(no):
                self.gate("plan")
                card = test_send_to.CARD.format("the total", "Built on: 1\n").replace("Keep the total, look again.", no)
                (self.kept() / "tasks.md").write_text(f"## Decision\n\n{card}\nVERDICT: READY\n", encoding="utf-8")
                self.assertIn(f'Run `workshop send-to repo/DE-1 tasks "{no}"`', self.refused("approve", no))
                self.assertIn(f'Run `workshop send-to repo/DE-1 tasks "{no}"`', self.refused("answer", no))
                self.sends("send-to", "tasks", no)
                self.assertEqual((self.run_now().stands, self.run_now().current["id"]), ("working", "tasks"))

    def test_words_that_fit_a_yes_and_a_no_are_the_no(self):
        self.gate("plan")
        card = test_send_to.CARD.format("the total", "Built on: 1\n").replace("Keep the total, look again.", "Fix the total now?")
        (self.kept() / "tasks.md").write_text(f"## Decision\n\n{card}\nVERDICT: READY\n", encoding="utf-8")
        self.assertIn('Run `workshop send-to repo/DE-1 tasks "Fix the total now?"`', self.refused("approve", "fix the total now"))
        self.sends("approve", "Fix the total now.")

    def test_each_way_to_answer_reads_the_same_words_as_the_same_option(self):
        for no in ("Start building.", "start  building?", "Fix the total now?", "fix the total now"):
            for said in (no, "Start building", "START BUILDING", "Fix the total now.", "FIX THE TOTAL NOW"):
                with self.subTest(no=no, said=said):
                    run = self.gate("plan")
                    card = test_send_to.CARD.format("the total", "Built on: 1\n").replace("Keep the total, look again.", no)
                    (self.kept() / "tasks.md").write_text(f"## Decision\n\n{card}\nVERDICT: READY\n", encoding="utf-8")
                    [box] = question_guard.gate_cards(question_guard.gate_row(self.engine, run))
                    yes = stops.meant(self.engine, run, said)[0] == "approve"
                    self.assertEqual(question_guard.picked(box, said)[1] == "approve", yes)
                    self.assertIn(asks.option(box, asks.spelled(box, said))[2], ("approve",) if yes else ("send-to tasks",))
                    self.assertFalse(yes and said == no)
                    self.sends("approve", said, code=0 if yes else 1)

    def test_a_no_on_one_of_several_cards_is_never_the_yes_it_looks_like(self):
        self.gate("plan")
        first, second = (test_send_to.CARD.format(what, "Built on: 1\n") for what in ("the total", "the date"))
        (self.kept() / "tasks.md").write_text(f"## Decision\n\n{first}{second.replace('Keep the date, look again.', 'Start building.')}\nVERDICT: READY\n", encoding="utf-8")
        self.assertIn('Run `workshop send-to repo/DE-1 tasks "Start building."`', self.refused("approve", "Start building."))
        self.assertIn("isn't built on that answer", self.refused("approve", "Fix the total now."))
        self.sends("approve", "Start building")

    def test_a_yes_sent_as_a_change_names_the_approve(self):
        for name, said, fit in (("own", "start building", ""), ("release", DATA_WAIT, f' "{DATA_WAIT}"'), ("proposal", "Fine", ""), ("release", "They're done", "")):
            self.gate(name)
            self.assertIn(f"Run `workshop approve repo/DE-1{fit}`", self.refused("send-to", said), name)
        for said, fit in (("places: none", ' "places: none"'), ("Post it", "")):
            self.gate("analysis")
            self.assertIn(f"Run `workshop approve repo/DE-1{fit}`", self.refused("send-to", "write-up", said))

    def test_a_yes_with_no_step_or_quotes_names_the_approve_at_every_gate(self):
        for name, label in YES.items():
            says = [(label, ""), (label.upper(), "")]
            says += [(DATA_WAIT, f' "{DATA_WAIT}"')] * (name in ("release", "after-merge-by-hand"))
            says += [("places: none", ' "places: none"'), ("Places: wiki: Ops", ' "Places: wiki: Ops"')] * (name == "analysis")
            for said, fit in says:
                for words in ([said], said.split()):
                    with self.subTest(name=name, words=words):
                        self.gate(name)
                        self.assertIn(f"Run `workshop approve repo/DE-1{fit}`", self.refused("send-to", *words))

    def test_a_label_with_a_space_too_many_is_still_that_label(self):
        self.gate("proposal")
        self.assertIn('Run `workshop send-to repo/DE-1 "n"`', self.refused("approve", "Skip  it"))
        self.sends("send-to", "Skip  it")
        self.assertEqual(self.run_now().decided, {"1": "skip"})
        self.gate("release")
        self.sends("approve", "Waiting  on data")
        self.assertEqual((self.run_now().stands, self.run_now().on_data), ("wait", True))

    def test_no_words_or_the_name_of_a_step_asks_for_the_note(self):
        for name in OPEN:
            run = self.gate(name)
            for said in ("", "  ", run.pipeline["steps"][0]["id"], run.current["id"]):
                self.assertIn('Say what to change: `workshop send-to repo/DE-1 "<note>"`', self.refused("send-to", said), (name, said))

    def test_a_step_where_none_fits_changes_nothing(self):
        for name, step in (("proposal", "sweep"), ("proposal", "Keep"), ("release", "tasks")):
            self.gate(name)
            self.assertIn('Put your note in quotes: `workshop send-to repo/DE-1 "<note>"`', self.refused("send-to", step, "it open"))

    def test_a_refused_answer_gives_the_one_command_for_its_words_and_that_works(self):
        for name in YES:
            for text in (YES[name], *WORDS, *[DATA_WAIT] * (name in ("release", "after-merge-by-hand")), *["places: none"] * (name == "analysis"), *["Skip it"] * (name == "proposal")):
                for who in (TERMINAL, BOARD, {}):
                    with self.subTest(name=name, text=text, who=who):
                        self.gate(name)
                        err = self.refused("answer", text, **who)
                        self.assertIn("which takes no `answer`", err)
                        [line] = re.findall(r"Run `(workshop .+)`\.$", err.strip(), re.S)
                        self.assertNotIn("workshop answer", err)
                        _, command, ref, *words = shlex.split(line)
                        self.assertEqual((command == "approve", ref), (text in (YES[name], DATA_WAIT, "places: none"), "repo/DE-1"))
                        self.sends(command, *words)
        self.gate("own")
        self.assertIn('Use `workshop approve repo/DE-1` or `workshop send-to repo/DE-1 "<note>"`', self.refused("answer", "tasks"))

    def test_no_card_or_text_of_a_gate_names_answer(self):
        for name in YES:
            run = self.gate(name)
            options, _, typed = self.engine.choices(run)
            offered = [typed, *(command for _, command, _ in options)]
            for card in cards(self.engine, run):
                offered += [card.command, *(command for _, command, _ in card.options)]
            self.assertLessEqual({one.partition(" ")[0] for one in offered}, {"approve", "send-to", "drop-it"}, name)
            self.assertNotIn("answer", stops.ways(self.engine, run))
            self.assertNotIn("workshop answer", self.run_main("reject", "repo/DE-1", "No", **TERMINAL)[2])

    def test_the_second_of_two_send_tos_leaves_the_next_proposal(self):
        self.gate("proposal")
        mark = self.engine.stop_mark("repo/DE-1")
        self.sends("send-to", "n")
        before = self.all_of_it()
        with test_send_to.mock.patch.object(self.engine, "stop_mark", side_effect=[mark, self.engine.stop_mark("repo/DE-1")]):
            self.assertIn(stops.MOVED, self.sends("send-to", "n", code=1))
        self.assertEqual((self.all_of_it(), self.run_now().decided), (before, {"1": "skip"}))


for name in [name for name in dir(test_send_to.Sends) if name.startswith("test_")]:
    setattr(GateCommands, name, None)  # its tests run in test_send_to.py


if __name__ == "__main__":
    unittest.main()
