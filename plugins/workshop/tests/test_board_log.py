import isolation  # noqa: F401
import collections
import curses
import random
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.backlog import SNAPSHOT  # noqa: E402
from workshop.board import ANSWER, Ask, Board  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.stats import stats, stats_data  # noqa: E402
from workshop.store import Store  # noqa: E402
from workshop.usage import stamp  # noqa: E402
from board_fakes import event, pr, run  # noqa: E402
from test_board_keys import Screen  # noqa: E402

STOP = "2026-10-31T12:30:00Z"
SECRET = "work item title that must not be logged"
TYPED = "my own words"


class Logged(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        inline = mock.patch("workshop.board.threading.Thread", side_effect=lambda target, daemon: mock.Mock(start=target))  # a real one can log while the folder is deleted
        inline.start()
        self.addCleanup(inline.stop)
        self.store = Store(Path(tmp.name))
        self.now = stamp(STOP) + 100.0
        self.stopped_at = STOP
        self.tools = mock.Mock()
        engine = mock.Mock(store=self.store, tools=self.tools, **{"queue_place.return_value": 0, "reviewable.return_value": False, "review_ready.return_value": False, "delivered.return_value": False, "handover.return_value": "", "budget.return_value": None})
        engine.throttle.hold_new.return_value = ""
        engine.throttle.pace.return_value = {"5h": (10, 3600)}
        engine.choices = lambda found: Engine.choices(engine, found)
        engine.targets = lambda found: Engine.targets(engine, found)
        self.board = Board(engine, {"repos": {}}, lambda: self.now)
        self.stop("1")

    def stop(self, key):
        self.store.save(run(key, "stop", reason="Stuck", pane=f"w{key}:p1"))
        with mock.patch("workshop.store.now", return_value=self.stopped_at):
            self.store.note("r", key, "stop", reason="Stuck")
        self.board.seen = None
        self.board.reload()

    def logged(self, kind):
        return [e for e in self.store.history() if e.get("held_as", e["type"]) == kind]

    def drawn(self, width=120):
        self.board.draw(Screen(width), collections.defaultdict(int))

    def type_in(self, text):
        for letter in text:
            self.board.press(ord(letter))

    def answer(self, *keys, typed=""):
        self.board.press(ANSWER)
        self.type_in(typed)
        for key in keys:
            self.board.press(key)
        self.board.press(10)
        return self.logged("board_ask")[-1]

    def test_an_ask_is_shown_once_however_often_it_redraws(self):
        for _ in range(20):
            self.board.seen = None
            self.board.reload()
            self.drawn()
        self.assertEqual([e["what"] for e in self.logged("board_ask")], ["shown"])
        self.assertEqual((self.logged("board_ask")[0]["repo"], self.logged("board_ask")[0]["key"]), ("r", "1"))

    def test_a_new_stop_of_the_same_run_is_shown_again(self):
        self.stopped_at = "2026-10-31T12:40:00Z"
        self.stop("1")
        self.assertEqual(len(self.logged("board_ask")), 2)

    def test_enter_on_an_ask_is_a_peek_and_on_a_running_run_is_not(self):
        self.board.press(10)
        self.assertEqual([e["what"] for e in self.logged("board_ask")], ["shown", "peeked"])
        self.board.press(27)
        self.board.press(ord("q"))
        self.store.save(run("2", "working"))
        self.board.seen = None
        self.board.reload()
        self.board.enter(("r", "2"))
        self.assertEqual(len(self.logged("board_ask")), 2)

    def test_a_click_opens_the_detail_on_a_narrow_window_and_counts(self):
        self.drawn(100)
        top, left = next((top, left) for top, left, _, action in self.board.regions if action == ("r", "1"))
        self.board.mouse(left, top, curses.BUTTON1_PRESSED, 100)
        self.board.mouse(left, top, curses.BUTTON1_RELEASED, 100)
        self.assertEqual(self.board.open, ("r", "1"))
        self.assertEqual([e["what"] for e in self.logged("board_ask")], ["shown", "peeked"])

    def peeked(self):
        return [e["key"] for e in self.logged("board_ask") if e["what"] == "peeked"]

    def click(self, ref):
        self.drawn(170)
        x, y = next((left, top) for top, left, _, action in self.board.regions if action == ref)
        self.board.mouse(x, y, curses.BUTTON1_PRESSED, 169)
        self.board.mouse(x, y, curses.BUTTON1_RELEASED, 169)

    def test_a_click_that_picks_a_question_on_a_wide_window_is_one_peek(self):
        self.stop("2")
        self.store.save(run("3", "working"))
        self.board.seen = None
        self.board.reload()
        for key, wanted in (("2", ["2"]), ("2", ["2"]), ("3", ["2"]), ("1", ["2", "1"]), ("1", ["2", "1"])):
            self.click(("r", key))
            self.assertEqual((self.peeked(), self.board.open), (wanted, None))
        self.board.press(curses.KEY_DOWN, 169)
        self.board.press(curses.KEY_UP, 169)
        self.assertEqual(self.peeked(), ["2", "1"])

    def test_a_click_on_the_row_already_picked_never_counts_again(self):
        """Many orders of clicks, each made twice."""
        rng = random.Random(1158)
        self.stop("2")
        self.store.save(run("3", "working"))
        self.board.seen = None
        self.board.reload()
        wanted, last = [], ""
        for key in rng.choices("123", k=60):
            wanted += [key] * (key != last and key != "3")
            last = key
            for _ in range(2):
                self.click(("r", key))
                self.assertEqual(self.peeked(), wanted)

    def test_a_click_on_the_row_on_show_as_the_board_opens_never_counts(self):
        self.stop("2")
        self.drawn(170)
        first = self.board.selected(self.board.lines(169))
        self.assertIsNone(self.board.picked)
        self.click(first)
        self.assertEqual((self.board.picked, self.peeked()), (first, []))

    def test_a_click_on_a_pr_counts_for_the_run_that_asks(self):
        url = "https://github.com/o/r/pull/7"
        self.store.write(SNAPSHOT, {"repos": {}, "prs": {"polled_at": 1.0, "error": "", "items": [pr(url, mine=True, state="open"), pr(url[:-1] + "8", number=8)]}})
        self.store.save(run("1", "stop", reason="Stuck", replying=True, pr=url))
        self.board.seen = None
        self.board.reload()
        self.click(("#pr", url[:-1] + "8"))
        self.assertEqual(self.peeked(), [])
        self.click(("#pr", url))
        self.assertEqual(self.peeked(), ["1"])

    def test_a_click_on_a_run_that_waits_for_a_talk_never_counts(self):
        """Its row has a question, but `a` has no answer to take."""
        self.store.save(run("2", "working", your_turn=True))
        self.board.seen = None
        self.board.reload()
        self.click(("r", "2"))
        self.assertIn("2 waits for you to talk", self.board.panel(169)[0].text)
        self.assertEqual(self.peeked(), [])

    def test_esc_on_the_card_is_a_peek(self):
        self.board.press(ANSWER)
        self.board.press(27)
        self.assertEqual([e["what"] for e in self.logged("board_ask")], ["shown", "peeked"])

    def test_a_snooze_is_logged_by_kind_alone(self):
        self.board.press(ord("z"))
        self.board.press(10)
        found = self.logged("board_ask")[-1]
        self.assertEqual((found["what"], found["repo"], found["key"]), ("snoozed", "r", "1"))
        self.assertEqual(set(found) - {"at", "type", "repo", "key", "what"}, set())

    def test_answering_logs_both_times_from_the_clock(self):
        self.board.press(ANSWER)
        self.now += 25.0
        self.board.press(10)
        found = self.logged("board_ask")[-1]
        self.assertEqual((found["what"], found["waited"], found["took"]), ("answered", 125.0, 25.0))

    def test_what_you_chose_is_first_other_own_or_talk(self):
        self.assertEqual(self.answer()["chose"], "recommended")
        self.stop("1")
        self.assertEqual(self.answer(curses.KEY_DOWN, curses.KEY_DOWN)["chose"], "talk")
        self.stop("1")
        self.assertEqual(self.answer(typed=TYPED)["chose"], "own")
        self.board.begin_note(Ask("r/1", "Which?", (), (("A", "retry", ""), ("B", "retry", "b"), ("Talk", "talk", "")), "Say", "retry", counted=True))
        self.board.press(curses.KEY_DOWN)
        self.board.press(10)
        self.assertEqual(self.logged("board_ask")[-1]["chose"], "other")

    def test_the_option_a_card_recommends_logs_recommended(self):
        self.board.begin_note(Ask("r/1", "Which?", (), (("A", "retry", ""), ("B", "retry", "b"), ("Talk", "talk", "")), "Say", "retry", counted=True, recommended=True))
        self.board.press(10)
        self.assertEqual(self.logged("board_ask")[-1]["chose"], "recommended")

    def test_a_card_that_offers_only_a_talk_logs_talk_and_no_options(self):
        self.board.begin_note(Ask("r/1", "Which?", (), (("Talk", "talk", ""),), "Answer", "answer", counted=True))
        self.board.press(curses.KEY_UP)
        self.board.press(10)
        found = self.logged("board_ask")[-1]
        self.assertEqual((found["chose"], found["options"]), ("talk", 0))

    def test_opens_since_the_stop_are_counted_by_kind(self):
        self.board.press(10)  # the detail
        self.board.record.opened(self.board.runs[0], "reports")
        self.board.record.opened(self.board.runs[0], "reports")
        self.board.press(ord("g"))
        self.board.record.opened(self.board.runs[0], "work_items")
        self.board.press(27)
        found = self.answer()
        self.assertEqual((found["reports"], found["diffs"], found["work_items"]), (2, 1, 1))

    def test_opening_a_report_g_and_o_each_count_for_their_kind(self):
        self.board.press(10)
        self.board.enter(("#file", __file__))
        self.board.press(ord("g"))
        self.board.runs[0] = self.board.runs[0].__class__(**{**self.board.runs[0].__dict__, "pr": "https://example.test/pull/1"})
        self.board.engine.tools.open_link.return_value = ""
        self.board.press(ord("o"))
        self.board.press(27)
        self.board.press(27)
        found = self.answer()
        self.assertEqual((found["reports"], found["diffs"], found["work_items"]), (1, 2, 0))

    def test_o_on_a_backlog_row_counts_as_its_work_item(self):
        self.board.snapshot = {"repos": {"r": {"items": [{"key": "1", "title": "New one", "url": "https://example.test/1", "column": "new"}]}}}
        self.board.open = ("#work-item", "r/1")
        self.board.engine.tools.open_link.return_value = ""
        self.board.press(ord("o"))
        self.board.open = None
        self.board.engine.tools.open_link.assert_called_once_with("https://example.test/1")
        found = self.answer()
        self.assertEqual((found["reports"], found["diffs"], found["work_items"]), (0, 0, 1))

    def test_no_line_holds_what_you_typed_or_an_option_label(self):
        self.board.begin_note(Ask("r/1", SECRET, (SECRET,), ((SECRET, "retry", SECRET), ("Talk", "talk", "")), "Say", "retry", counted=True))
        self.board.press(10)
        self.board.press(ANSWER)
        self.type_in(TYPED)
        self.board.press(10)
        self.assertEqual([e["what"] for e in self.logged("board_ask")].count("answered"), 2)
        text = (self.store.root / "events.jsonl").read_text(encoding="utf-8")
        self.assertNotIn(SECRET, text)
        self.assertNotIn(TYPED, text)

    def test_a_session_logs_when_it_opened_and_the_seconds_to_the_first_action(self):
        self.assertEqual([e["what"] for e in self.logged("board_session")], ["opened"])
        self.assertEqual((self.logged("board_session")[0]["repo"], self.logged("board_session")[0]["key"]), ("workshop", "board"))
        self.board.press(curses.ERR)
        self.board.mouse(0, 0, curses.BUTTON4_PRESSED, 120)
        self.board.mouse(0, 0, curses.REPORT_MOUSE_POSITION, 120)
        self.assertEqual(len(self.logged("board_session")), 1)
        self.now += 7.0
        self.board.press(ord("j"))
        self.now += 7.0
        self.board.press(ord("j"))
        acted = [e for e in self.logged("board_session") if e["what"] == "acted"]
        self.assertEqual([e["seconds"] for e in acted], [7.0])

    def test_a_click_is_a_first_action_too(self):
        self.drawn()
        self.board.mouse(0, 0, curses.BUTTON1_PRESSED, 120)
        self.assertEqual(len([e for e in self.logged("board_session") if e["what"] == "acted"]), 1)

    def test_each_tab_is_logged_once_by_key_and_by_click(self):
        self.board.press(9)
        self.board.press(curses.KEY_BTAB)
        self.board.press(9)
        self.drawn()
        top, left = next((top, left) for top, left, _, action in self.board.regions if action == "tab:2")
        self.board.mouse(left, top, curses.BUTTON1_PRESSED, 120)
        self.board.mouse(left, top, curses.BUTTON1_PRESSED, 120)
        tabs = [e["tab"] for e in self.logged("board_session") if e["what"] == "tab"]
        self.assertEqual(tabs, ["Backlog", "Now", "Delivery"])

    def test_events_are_on_disk_as_they_happen(self):
        self.board.press(9)
        self.assertEqual(len(self.logged("board_session")), 3)  # opened, acted, tab


class Figures(unittest.TestCase):
    def log(self):
        def ask(key, **fields):
            return event("board_ask", key, **{"what": "answered", "options": 2, "reports": 0, "diffs": 0, "work_items": 0, **fields})
        session = {"repo": "workshop", "key": "board"}
        return [
            {**event("board_session"), **session, "what": "opened"},
            {**event("board_session"), **session, "what": "opened"},
            {**event("board_session"), **session, "what": "acted", "seconds": 4.0},
            {**event("board_session"), **session, "what": "acted", "seconds": 10.0},
            {**event("board_session"), **session, "what": "tab", "tab": "Backlog"},
            {**event("board_session"), **session, "what": "tab", "tab": "Review"},
            {**event("board_session"), **session, "what": "tab", "tab": "Usage"},
            ask("1", took=10.0, waited=100.0, chose="recommended", reports=2),
            ask("2", took=30.0, waited=300.0, chose="other"),
            ask("3", took=20.0, waited=None, chose="own"),
            ask("4", took=50.0, waited=None, chose="talk", options=0),
        ]

    def test_each_figure_comes_with_its_count(self):
        found = stats_data(self.log())["board"]
        self.assertEqual((found["answers"], found["median_seconds_to_answer"]), (4, 25.0))
        self.assertEqual((found["answers_with_a_wait"], found["median_seconds_waited"]), (2, 200.0))
        self.assertEqual((found["took_first"], found["answers_offering_options"]), (1, 3))
        self.assertEqual(found["reports_per_answer"], 0.5)
        self.assertEqual((found["first_actions"], found["median_seconds_to_first_action"]), (2, 7.0))
        self.assertEqual((found["sessions"], found["tabs_per_session"]), (2, 1.5))

    def test_they_print_when_nothing_was_spent(self):
        text = stats(self.log())
        self.assertIn("median 25 (4 answers)", text)
        self.assertIn("median 200 (2 answers)", text)
        self.assertIn("took the first option: 1 of 3", text)
        self.assertIn("reports opened per answered ask: 0.50 (4 answers)", text)
        self.assertIn("median 7 (2 sessions)", text)
        self.assertIn("tabs visited per session: 1.50 (2 sessions)", text)

    def test_an_empty_log_prints_nothing_recorded(self):
        self.assertEqual(stats([]), "Nothing recorded yet.")


if __name__ == "__main__":
    unittest.main()
