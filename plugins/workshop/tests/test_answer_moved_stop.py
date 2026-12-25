"""A command that answers a stop acts only on the stop it was meant for: features/asks.md."""

import isolation  # noqa: F401
import contextlib
import itertools
import json
import os
import random
import unittest
from unittest import mock

import test_asks
from fakes import FakeTools
from workshop import __main__ as cli
from workshop import stops
from workshop.board import Board
from workshop.shell import ToolError
from workshop.tools import STOP_ENV, Tools

FAILED = {"stands": "stop", "step": 2, "reason": "The verify step failed."}
GATE = {"stands": "wait", "step": 1, "reason": "Accept the plan?"}
ASKED = {"stands": "wait", "step": 0, "reason": f"plan asks: {test_asks.CARD}"}
# each command, the stop it fits, its other words and the function that acts
COMMANDS = {
    "approve": (GATE, (), "workshop.engine.Engine.approve"),
    "send-to": (FAILED, ("plan", "Split it"), "workshop.engine.Engine.send_to"),
    "answer": (ASKED, ("Use the old one",), "workshop.engine.Engine.answer"),
    "retry": (FAILED, ("Again",), "workshop.engine.Engine.retry"),
    "override": (FAILED, ("Fine",), "workshop.engine.Engine.accept"),
    "merge-listed": (GATE, (), "workshop.__main__.merge_listed"),
    "drop": (FAILED, ("Too big",), "workshop.engine.Engine.drop"),
}
LETTERS = ["a", "b", " ", "\n", "\r", "\t", '"', "'", "\\", "`", "$", "|", "{", "}", "=", "%", "ā", "č", "ē", "ņ", "š", "ž", "Ķ", "€", "\U0001f600", "\x00", "\u2028"]


class MovedStop(unittest.TestCase):
    setUp = test_asks.Listed.setUp
    save = test_asks.Listed.save
    stop = test_asks.Listed.stop
    run_main = test_asks.Listed.run_main
    decided = test_asks.Listed.decided

    def mark(self, key="1"):
        run = self.store.find(f"r/{key}")
        return stops.mark(run, self.store.events(run))

    def state(self):
        """What a command that sends nothing leaves as it was."""
        run = self.store.find("r/1")
        return run.stands, run.step, run.reason, run.turn_at, len([e for e in self.store.events(run) if e["type"] != "github_limit"])

    @contextlib.contextmanager
    def acting(self, command, then=lambda run: None):
        """The function that acts for `command`, which does `then` to the run and nothing else."""
        where = COMMANDS[command][2]
        sent = []

        def act(*args, **kwargs):
            run = next(one for one in args if hasattr(one, "pipeline"))
            sent.append((args, kwargs, STOP_ENV in os.environ))
            then(run)
            return "" if command == "merge-listed" else run

        with mock.patch(where, autospec=True, side_effect=act), mock.patch("workshop.engine.Engine.explain", return_value=""):
            yield sent

    def overtaken(self, move, *argv, via="", stop=None):
        """`argv`, with `move` happening while it waits for the lock."""
        real, waiting = cli.take_turn, [move]

        def turn(*args, **kwargs):
            if waiting:
                waiting.pop()()
            real(*args, **kwargs)

        handed = {} if stop is None else {STOP_ENV: stop}
        with mock.patch.object(cli, "take_turn", turn), mock.patch.dict(os.environ, handed):
            return self.run_main(*argv, via=via)

    def through(self, *argv):
        """`Tools.workshop` as it is, with its process stood in for by `main` under the same environment."""

        def ran(program, *args, env):
            with mock.patch.dict(os.environ, env, clear=True):
                code, out, err = self.run_main(*args)
            if code:
                raise ToolError(err)
            return out

        with mock.patch("workshop.tools.run", ran):
            return Tools.__new__(Tools).workshop(*argv)

    def board(self):
        engine = cli.Engine(FakeTools(self.tmp), self.store, lambda *args: None, mock.Mock())
        return Board(engine, {"repos": {}})

    def board_sends(self, board, stop, *argv):
        board.refreshing, board.pending = True, []
        board.send(*argv, stop=stop, then=("r/1", None))
        with mock.patch.object(board, "catch_up"), mock.patch.object(board.engine.tools, "workshop", self.through, create=True):
            board.work_through()

    def moves(self):
        """Each way a run can leave the stop it's at."""

        def again():
            self.store.event(self.store.find("r/1"), "stop", reason="x")

        def reason():
            self.save(**(self.fields | {"reason": self.fields["reason"] + " And more."}))

        def step():
            self.save(**(self.fields | {"step": (self.fields["step"] + 1) % 3}))

        def on():
            self.save(**(self.fields | {"stands": "working"}))

        return {"again": again, "reason": reason, "step": step, "on": on}

    def test_it_acts_only_while_the_run_is_at_the_expected_stop(self):
        for command, path, move in itertools.product(COMMANDS, ["terminal", "handed", "board"], ["none", "again", "reason", "step", "on"]):
            self.fields, words, _ = COMMANDS[command]
            self.stop(**self.fields)
            act = self.moves().get(move, lambda: None)
            guarded = not (command == "drop" and path == "terminal")
            with self.subTest(command=command, path=path, move=move), self.acting(command) as sent:
                before, logged = self.mark(), len(self.decided())
                if path == "board":
                    board = self.board()
                    stop = board.stop_now("r/1")
                    act()
                    after = self.state()
                    self.board_sends(board, stop, command, "r/1", *words)
                    refused = bool(board.refused)
                else:
                    after = []

                    def moved():
                        act()
                        after.append(self.state())

                    code, _, err = self.overtaken(moved, command, "r/1", *words, stop=before if path == "handed" else None)
                    after = after[0] if after else self.state()
                    refused = code != 0
                    if refused:
                        self.assertIn(stops.MOVED, err)
                wanted = guarded and move != "none"
                self.assertEqual((refused, len(sent)), (wanted, 0 if wanted else 1))
                if wanted:
                    self.assertEqual((self.state(), len(self.decided())), (after, logged))

    def test_a_decision_answered_after_its_run_moved_sends_nothing(self):
        chance = random.Random(1247)
        for trial in range(30):
            command, move = chance.choice(["approve", "retry"]), chance.choice(["none", *self.moves()])
            self.fields = COMMANDS[command][0]
            self.stop(**self.fields)
            number = str(json.loads(self.run_main("needs-you", "--json")[1])["decisions"][0]["number"])
            with self.subTest(trial=trial, command=command, move=move), self.acting(command, lambda run: self.store.event(run, run.stands, reason=run.reason)) as sent:
                logged = len(self.decided())
                code, _, err = self.overtaken(self.moves().get(move, lambda: None), "decide", number, "1")
                wanted = (0, False, 1, 1) if move == "none" else (1, True, 0, 0)
                self.assertEqual((code, f"Decision {number} is gone." in err, len(sent), len(self.decided()) - logged), wanted, err)

    def test_the_stop_handed_over_reads_back_equal_for_any_reason(self):
        chance = random.Random(1247)
        texts = ['say "no"', "two\nlines", "Latvian: āčēģīķļņšūž", ""]
        texts += ["".join(chance.choices(LETTERS, k=chance.randint(0, 60))) for _ in range(40)]
        board = self.board()
        for text in texts:
            self.stop(**(FAILED | {"reason": text}))
            with self.subTest(text=text), self.acting("retry") as sent:
                self.board_sends(board, board.stop_now("r/1"), "retry", "r/1", "Again")
                self.assertEqual((board.refused, len(sent)), ([], 1), board.message)

    def test_the_stop_is_no_part_of_the_words_and_nothing_started_inherits_it(self):
        self.stop(**FAILED)
        with self.acting("retry") as sent:
            self.overtaken(lambda: None, "retry", "r/1", "Use", "v2", stop=self.mark())
        ((args, _, inherited),) = sent
        self.assertEqual((args[2], inherited), ("Use v2", False))

    def test_the_same_answer_twice_for_one_stop_acts_once(self):
        self.stop(**FAILED)
        stop = self.mark()

        def stops_again(run):
            self.store.event(run, "stop", reason=run.reason)

        with self.acting("retry", stops_again) as sent:
            codes = [self.overtaken(lambda: None, "retry", "r/1", "Again", via="board", stop=stop)[0] for _ in range(2)]
        self.assertEqual((codes, len(sent)), ([0, 1], 1))

    def test_a_board_that_hands_over_no_stop_has_it_taken_as_the_command_starts(self):
        for command, (fields, words, _) in COMMANDS.items():
            self.fields = fields
            self.stop(**fields)
            with self.subTest(command), self.acting(command) as sent:
                self.assertEqual(self.overtaken(self.moves()["again"], command, "r/1", *words, via="board")[0], 1)
                self.assertEqual(sent, [])
                self.assertEqual(self.overtaken(lambda: None, command, "r/1", *words, via="board")[0], 0)
                self.assertEqual(len(sent), 1)

    def test_a_stop_it_cannot_read_is_refused(self):
        for handed in ("", "rubbish", '{"stop": 1}', stops.NO_STOP):
            self.stop(**FAILED)
            with self.subTest(handed=handed), self.acting("retry") as sent:
                code, _, err = self.overtaken(lambda: None, "retry", "r/1", "Again", stop=handed)
                self.assertEqual((code, sent), (1, []), err)

    def test_a_run_with_no_stop_takes_override_and_send_to_until_it_stops(self):
        for command in ("override", "send-to"):
            _, words, _ = COMMANDS[command]
            waiting = FAILED | {"stands": "working", "reason": ""}
            with self.subTest(command), self.acting(command) as sent:
                self.save(**waiting)
                code, _, err = self.overtaken(lambda: None, command, "r/1", *words)
                self.assertEqual((code, len(sent)), (0, 1), err)
                code, _, err = self.overtaken(lambda: self.stop(**FAILED), command, "r/1", *words)
                self.assertEqual((code, len(sent)), (1, 1), err)
                self.assertIn(stops.MOVED, err)

    def test_a_refusal_at_another_kind_of_stop_names_what_fits(self):
        self.stop(**GATE)
        with self.acting("approve") as sent:
            code, _, err = self.overtaken(lambda: self.stop(**FAILED), "approve", "r/1")
        self.assertEqual((code, sent), (1, []))
        self.assertIn(stops.MOVED, err)
        self.assertIn("a failure, which takes no `approve`", err)

    def test_drop_from_the_board_works_with_a_broken_card_and_not_after_a_new_turn(self):
        board = self.board()
        self.stop(**(GATE | {"step": 0, "reason": "plan asks: Ask: half a card"}))
        with self.acting("drop") as sent:
            self.board_sends(board, board.stop_now("r/1"), "drop", "r/1")
            self.assertEqual((board.refused, len(sent)), ([], 1), board.message)
        self.save(stands="working", your_turn=True, reason="", turn_at=1.0)
        stop = board.stop_now("r/1")
        with self.acting("drop") as sent:
            code, _, err = self.overtaken(lambda: self.save(stands="working", your_turn=True, reason="", turn_at=2.0), "drop", "r/1", via="board", stop=stop[0])
        self.assertEqual((code, sent), (1, []), err)

    def test_decide_refuses_a_number_that_now_belongs_to_another_question(self):
        (self.tmp / "card.md").write_text(test_asks.LEAD, encoding="utf-8")
        self.assertEqual(self.run_main("ask", str(self.tmp / "card.md"))[0], 0)
        handed = self.board().stop_now("1")[0]
        code, _, err = self.overtaken(lambda: None, "decide", "1", "yes", via="board", stop="lead|1|another")
        self.assertEqual((code, "Decision 1 is gone." in err, self.decided()), (1, True, []), err)
        code, _, err = self.overtaken(lambda: None, "decide", "1", "yes", via="board", stop=handed)
        self.assertEqual((code, len(self.decided())), (0, 1), err)


if __name__ == "__main__":
    unittest.main()
