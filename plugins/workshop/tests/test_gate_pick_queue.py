"""A pick that settles a design leaves the queue to a question of its own: features/gate_pick.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import FakeTickets  # noqa: E402
from test_gate_pick import Gate, card, report  # noqa: E402
from workshop import workstreams  # noqa: E402
from workshop.board import Board  # noqa: E402
from workshop.features import asks, without_me  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.sources import PrepareSource  # noqa: E402

TALK, GATE = {"id": "design", "kind": "agent", "prompt": "tasks.md"}, {"id": "approve", "kind": "gate", "report": "design", "label": "designed", "then": {"REJECTED": {"goto": "design", "max": 9}}}
WORDS = "Use the old one. Quick, but mixed."


class Planning(Gate):
    """A prepare run at a gate on its design."""

    def setUp(self):
        super().setUp()
        self.tickets = FakeTickets()
        self.tickets.label, self.tickets.labelled = "ai", ["size-m", "risk-low"]
        self.tickets.ready = lambda: ["7"] if "ai" in self.tickets.tags else []
        self.source, self.clock = PrepareSource(self.tickets, {}), 1000.0
        self.engine.clock, self.engine.person = lambda: self.clock, True
        patch = mock.patch("workshop.launch.make_source", side_effect=lambda *_: self.tickets)
        patch.start()
        self.addCleanup(patch.stop)

    def act(self, command, ref, *words, still=None):
        if command != "queue":
            return super().act(command, ref, *words)
        self.sent.append((command, ref))
        if still:
            still()
        without_me.queue(self.engine, self.cfg, ref)
        return 0

    def designs(self, *more, text=""):
        run = self.engine.advance(self.engine.start("r", "prep-7", self.root, "main", {"name": "x", "steps": [TALK, GATE, *more]}, self.source, preparing=True))
        (self.engine.store.files(run) / "design.md").write_text(report(card()) + text, encoding="utf-8")
        self.tools.statuses[run.agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual((run.status, run.current["id"]), ("waiting", "approve"), run.reason)
        return run

    def picked(self):
        run = self.designs()
        self.act("approve", "r/prep-7", WORDS)
        return self.engine.store.load("r", run.key)

    def questions(self):
        return [one for one in asks.listing(self.engine, self.cfg) if one.kind == "queue"]

    def poll(self, **column):
        """The backlog as the next poll saves it, with the ticket in this column, or without it."""
        self.clock += 60
        self.engine.store.write("board.json", {"repos": {"r": {"polled_at": self.clock, "error": "", "items": [{"key": "7", "title": "Title", "url": "", **column}] if column else []}}})


class Settles(Planning):
    def test_a_pick_settles_the_design_and_never_queues(self):
        for way in (lambda run: self.act(*self.board(run, "Use the old one")), lambda run: self.decide("1")):
            self.setUp()
            run = self.designs(text="\nQUEUE: 1\n")
            self.assertEqual(self.labels(run)[0][:2], [f"{WORDS} (settles the plan, doesn't queue the ticket) (recommended)", "Add a table. Clean, but slower. (sends the plan back)"])
            way(run)
            self.assertEqual((self.engine.store.load("r", "prep-7").landed, self.tickets.ready()), ("designed", []))
            self.assertEqual(self.sent, [("approve", "r/prep-7", WORDS)])

    def test_the_question_has_its_own_number_and_what_it_takes_to_answer(self):
        self.tickets.guard_reason = "blocked by #5."
        self.designs()
        gate = self.found().number
        self.act("approve", "r/prep-7", WORDS)
        [one] = self.questions()
        self.assertNotEqual(one.number, gate)
        self.assertEqual((one.ask, one.ref), ("Queue r/7: Title?", "r/7"))
        self.assertEqual(one.why_now, ["Size: M. Risk: low.", "Waits on: #5.", "Clashes with: not known, as it has no list of files."])
        self.assertEqual([text for _, text, _, _ in one.options], ["Queue it", "Leave it designed"])
        self.assertIn("Queue r/7: Title?", asks.text_of(one))

    def test_a_fact_that_cant_be_read_is_given_as_not_known(self):
        run = self.designs()
        self.tickets.labels = self.tickets.guard = mock.Mock(side_effect=ToolError("GitHub is down"))
        self.act("approve", f"r/{run.key}", WORDS)
        [one] = self.questions()
        unread = "not known, as it can't be read: GitHub is down."
        self.assertEqual(one.ask, "Queue r/7: Title?")
        self.assertEqual(one.why_now, [f"Size: {unread} Risk: {unread}", f"Waits on: {unread}", "Clashes with: not known, as it has no list of files."])

    def test_a_title_that_cant_be_read_hides_no_other_fact(self):
        self.designs()
        self.tickets.guard_reason = "blocked by #5."
        self.tickets.get = mock.Mock(side_effect=ToolError("GitHub is down."))
        self.act("approve", "r/prep-7", WORDS)
        [one] = self.questions()
        self.assertEqual(one.ask, "Queue r/7?")
        self.assertEqual(one.why_now[:3], ["Title: not known, as it can't be read: GitHub is down.", "Size: M. Risk: low.", "Waits on: #5."])

    def test_the_question_names_each_run_that_shares_its_files(self):
        for kept, text in ((["src/a.py"], ""), ([], "\nFILES: src/c.py `src/a.py` (high confidence)\n")):
            with self.subTest(kept=kept, text=text):
                self.setUp()
                self.designs(text=text)
                workstreams.keep_one(self.engine.store, "r", "7", kept)
                for key, path in (("8", "src/b.py"), ("9", "src/a.py")):
                    other = self.engine.start("r", key, self.root, "main", {"name": "x", "steps": [{"id": "implement", "kind": "agent", "prompt": "implement.md"}]}, self.tickets)
                    other.files_planned = [path]
                    self.engine.store.save(other)
                self.act("approve", "r/prep-7", WORDS)
                self.assertEqual(self.questions()[0].why_now[-1], "Clashes with: r/9 over `src/a.py`.")

    def test_the_question_opens_whatever_a_read_fails_with(self):
        for file in ("planned.json", "workstreams/r--7/record.json"):
            for text in ("{", "[]"):
                with self.subTest(file=file, text=text):
                    self.setUp()
                    self.designs()
                    path = Path(self.engine.store.root) / file
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(text, encoding="utf-8")
                    self.act("approve", "r/prep-7", WORDS)
                    self.assertRegex(self.questions()[0].why_now[-1], r"^Clashes with: not known, as it can't be read: .+\.$")
        for failed in (TypeError("'NoneType' object is not subscriptable"), TimeoutError()):
            with self.subTest(failed=failed):
                self.setUp()
                self.designs()
                self.tickets.get = self.tickets.labels = self.tickets.guard = self.tickets.ready = mock.Mock(side_effect=failed)
                self.act("approve", "r/prep-7", WORDS)
                why = " ".join(self.questions()[0].why_now)
                for fact in ("Title", "Size", "Risk", "Waits on", "In the queue already"):
                    self.assertIn(f"{fact}: not known, as it can't be read: {str(failed) or 'TimeoutError'}.", why)

    def test_a_run_that_asks_later_or_took_no_pick_gets_no_question(self):
        self.designs({"id": "queue", "kind": "agent", "prompt": "queue.md", "queues": True})
        self.act("approve", "r/prep-7", WORDS)
        self.assertEqual(self.engine.store.load("r", "prep-7").current["id"], "queue")
        self.assertNotIn("queue", self.engine.store.read(asks.STATE))
        self.setUp()
        self.designs()
        self.act("approve", "r/prep-7")
        self.assertEqual((self.engine.store.load("r", "prep-7").landed, self.questions()), ("designed", []))

    def test_the_question_waits_for_the_run_to_leave_the_ticket_designed(self):
        run = self.designs({"id": "write-up", "kind": "agent", "prompt": "write-up.md"})
        self.act("approve", "r/prep-7", WORDS)
        self.assertEqual(self.questions(), [])
        run = self.engine.store.load("r", "prep-7")
        (self.engine.store.files(run) / "write-up.md").write_text("Done.\n", encoding="utf-8")
        self.tools.statuses[run.agent] = "idle"
        self.engine.advance(run)
        self.assertEqual(len(self.questions()), 1)


class Answers(Planning):
    def answer(self, choice):
        [one] = self.questions()
        return asks.decide(self.engine, self.cfg, str(one.number), choice)

    def decided(self):
        return [e["choice"] for e in self.engine.store.history() if e["type"] == "decided"]

    def test_a_yes_queues_and_a_no_leaves_it_designed(self):
        for choice, queued, said in (("yes", ["7"], "Queue it"), ("1", ["7"], "Queue it"), ("Queue it", ["7"], "Queue it"), ("no", [], "Leave it designed"), ("2", [], "Leave it designed")):
            with self.subTest(choice):
                self.setUp()
                self.picked()
                self.answer(choice)
                self.assertEqual((self.tickets.ready(), self.questions(), self.decided()), (queued, [], [said]))
                self.assertEqual(self.engine.store.load("r", "prep-7").landed, "designed")

    def test_other_words_answer_nothing(self):
        self.picked()
        with self.assertRaisesRegex(ToolError, "takes `yes`, `no` or one of its options"):
            self.answer("after the release")
        self.assertEqual((self.tickets.ready(), len(self.questions())), ([], 1))

    def test_a_yes_follows_the_rules_of_workshop_queue(self):
        self.picked()
        self.engine.person = False
        with self.assertRaisesRegex(ToolError, "7 waits for you"):
            self.answer("yes")
        self.assertEqual((self.tickets.ready(), len(self.questions())), ([], 1))

    def test_the_board_shows_it_and_answers_it(self):
        self.picked()
        board, sent = Board(self.engine, self.cfg, lambda: self.clock), []
        [row] = [row for row in board.standing().rows if row.ref[0] == "#ask"]
        self.assertEqual([one.name for one in board.standing().waiting()], ["r/7"])
        board.begin_note(board.lead_ask(row))
        self.assertEqual([label for label, _, _ in board.asking.options], ["Queue it", "Leave it designed"])
        board.send = lambda *args, **more: sent.append((args, more["stop"]))
        board.press(10)
        [(args, stop)] = sent
        number = str(self.questions()[0].number)
        self.assertEqual((args, stop), (("decide", number, "1"), board.stop_now(number)))


class GoesAway(Planning):
    def late(self, change):
        self.picked()
        [one] = self.questions()
        change()
        self.assertEqual(self.questions(), [])
        with self.assertRaisesRegex(ToolError, "is gone"):
            asks.decide(self.engine, self.cfg, str(one.number), "yes")
        self.assertEqual(self.sent, [("approve", "r/prep-7", WORDS)])

    def test_once_the_ticket_moved_on_a_late_answer_queues_nothing(self):
        def restarts():
            self.clock += 60
            self.engine.start("r", "prep-7", self.root, "main", {"name": "x", "steps": [TALK]}, self.source, preparing=True, restart=True)

        ways = {
            "queued": lambda: self.poll(column="queued"),
            "closed": lambda: self.poll(),
            "started": lambda: self.stopped("7"),
            "planned again": restarts,
            "queued by command": lambda: without_me.queue(self.engine, self.cfg, "r/7"),
        }
        for what, change in ways.items():
            with self.subTest(what):
                self.setUp()
                self.late(change)

    def test_a_ticket_queued_or_closed_since_the_last_poll_is_queued_by_no_answer(self):
        for what in ("queued", "closed"):
            with self.subTest(what):
                self.setUp()
                self.picked()
                number = str(self.questions()[0].number)
                self.tickets.is_closed, self.tickets.tags = what == "closed", ["ai"] if what == "queued" else []
                before = list(self.tickets.tags)
                try:
                    asks.decide(self.engine, self.cfg, number, "yes")
                except ToolError as refused:
                    self.assertIn("is closed, so nothing was queued", str(refused))
                self.assertEqual((self.tickets.tags, self.questions()), (before, []))

    def test_it_stays_while_the_ticket_is_designed_or_the_backlog_is_older(self):
        self.poll()
        self.clock += 60
        self.picked()
        self.assertEqual(len(self.questions()), 1)
        self.poll(column="designed")
        self.assertEqual(len(self.questions()), 1)


if __name__ == "__main__":
    unittest.main()
