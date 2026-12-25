import isolation  # noqa: F401
import collections
import curses
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workshop import board as board_module, events  # noqa: E402
from workshop.board import BACKLOG, TAB_KEY, Board  # noqa: E402
from workshop.boardview import recent  # noqa: E402
from workshop.features import board_timing, otel  # noqa: E402
from workshop.store import Store  # noqa: E402
from board_fakes import run, texts  # noqa: E402
from test_board_keys import Screen  # noqa: E402
from test_board_scale import fake_engine  # noqa: E402

HOUR = 3600
FIGURES = [f"{kind}{suffix}" for kind in ("keys", "reads", "draws") for suffix in ("", "_ms", "_slow_ms")]


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name))
        self.now = 1_800_000_000.0

    def logged(self):
        return [e for e in self.store.history() if e["type"] == "board_timing"]

    def timing(self):
        return board_timing.Timing(self.store, lambda: self.now)


class Figures(Case):
    def test_one_time_is_both_the_median_and_the_slowest_and_an_empty_kind_has_no_figure(self):
        timing = self.timing()
        timing.took("Now", "keys", 0.012)
        self.now += HOUR
        self.assertEqual(timing.hourly(3, 40), "")
        (found,) = self.logged()
        self.assertEqual([found[name] for name in ("tab", "runs", "events")], ["Now", 3, 40])
        self.assertEqual([found[name] for name in FIGURES], [1, 12.0, 12.0, 0, None, None, 0, None, None])

    def test_the_slowest_in_twenty_is_passed_by_one_time_in_twenty(self):
        timing = self.timing()
        for n in range(20, 0, -1):
            timing.took("Now", "draws", n / 1000)
        self.now += HOUR
        timing.hourly(0, 0)
        self.assertEqual([self.logged()[0][name] for name in ("draws", "draws_ms", "draws_slow_ms")], [20, 10.5, 19.0])

    def test_it_logs_each_tab_with_times_once_an_hour_and_starts_afresh(self):
        timing = self.timing()
        timing.took("Now", "keys", 0.001)
        timing.took("Usage", "draws", 0.001)
        self.now += HOUR - 1
        timing.hourly(0, 0)
        self.assertEqual(self.logged(), [])
        self.now += 1
        timing.hourly(0, 0)
        timing.hourly(0, 0)
        self.assertEqual([e["tab"] for e in self.logged()], ["Now", "Usage"])
        timing.took("Now", "keys", 0.002)
        self.now += HOUR
        timing.hourly(0, 0)
        self.assertEqual([(e["tab"], e["keys"]) for e in self.logged()], [("Now", 1), ("Usage", 0), ("Now", 1)])

    def test_a_clock_moved_back_or_a_long_sleep_gives_no_burst(self):
        timing = self.timing()
        timing.took("Now", "keys", 0.001)
        self.now -= 86400
        timing.hourly(0, 0)
        self.assertEqual(self.logged(), [])
        self.now += HOUR
        timing.hourly(0, 0)
        self.assertEqual(len(self.logged()), 1)
        timing.took("Now", "keys", 0.001)
        self.now += 10 * HOUR
        for _ in range(5):
            timing.hourly(0, 0)
        self.assertEqual(len(self.logged()), 2)

    def test_the_times_kept_have_a_bound_and_the_count_goes_on(self):
        timing = self.timing()
        for _ in range(board_timing.KEPT + 5):
            timing.took("Now", "draws", 0.001)
        self.assertEqual(len(timing.times["Now", "draws"]), board_timing.KEPT)
        self.now += HOUR
        timing.hourly(0, 0)
        self.assertEqual(self.logged()[0]["draws"], board_timing.KEPT + 5)

    def test_every_field_goes_to_the_telemetry_store_and_none_is_text_from_the_state(self):
        timing = self.timing()
        for kind in board_timing.KINDS:
            timing.took("Now", kind, 0.001)
        self.now += HOUR
        timing.hourly(1, 2)
        (line,) = self.logged()
        self.assertEqual(recent([line], 5), [])  # the list of what happened lately leaves it out
        sent = otel.record(line, events.table(), 0)["attributes"]
        self.assertEqual({one["key"] for one in sent}, {"ticket" if name == "key" else name for name in line if name != "at"})
        self.assertEqual(set(line) - set(events.COMMON), {"tab", "runs", "events", *FIGURES})

    def test_workshop_events_lists_it_with_its_fields(self):
        shown = events.render()
        for name in ("board_timing", *FIGURES):
            self.assertIn(f"`{name}`", shown)


class Looping(Case):
    """The board's own loop, on a screen where a wait for a key takes 100 seconds and a draw 5 milliseconds."""

    def setUp(self):
        super().setUp()
        self.timer = 0.0
        self.store.save(run("DE-77", "wait", reason="Which zzqx?"))
        (self.store.files(run("DE-77")) / "work-item.md").write_text("# DE-77: Secret words\n", encoding="utf-8")
        self.board = Board(fake_engine(self.store), {"repos": {}}, lambda: self.now)

    def loop(self, *keys, seen=None):
        """`keys` are each a key and the seconds the clock moves on while it's awaited."""
        case, waiting = self, list(keys)

        class Timed(Screen):
            def getch(self):
                if seen:
                    seen()
                key, passes = waiting.pop(0)
                case.now += passes
                case.timer += 100
                return key

            def timeout(self, delay):
                pass

            def refresh(self):
                case.timer += 0.005

        with mock.patch("time.perf_counter", lambda: self.timer), mock.patch.object(board_module.curses, "curs_set"), mock.patch.object(board_module.curses, "mousemask"), mock.patch.object(board_module.curses, "mouseinterval"), mock.patch.object(board_module, "sys"), mock.patch.object(self.board, "colours", return_value=collections.defaultdict(int)):
            self.board.loop(Timed(160))

    def test_an_hour_of_use_logs_each_tab_once_with_waits_left_out(self):
        self.loop((TAB_KEY, 0), (curses.KEY_BTAB, 0), (curses.KEY_DOWN, HOUR), (curses.KEY_DOWN, 0), (curses.KEY_DOWN, HOUR), (ord("q"), 0))
        found = self.logged()
        self.assertEqual([e["tab"] for e in found], ["Now", "Backlog", "Now"])
        now, backlog = found[0], found[1]
        self.assertEqual((now["keys"], backlog["keys"]), (2, 1))  # each switch counts for the tab it lands on
        self.assertEqual((now["reads"], backlog["reads"]), (2, 1))  # the ask shown at the start and each first visit to a tab
        self.assertGreater(now["draws"] + backlog["draws"], now["reads"] + backlog["reads"])  # an idle look found nothing, so it isn't one
        self.assertEqual((now["draws_ms"], backlog["draws_ms"]), (5.0, 5.0))
        self.assertLess(max(e[name] or 0 for e in found for name in ("keys_slow_ms", "reads_slow_ms", "draws_slow_ms")), 1000)
        self.assertEqual((now["runs"], now["events"] > 0), (1, True))
        for secret in ("DE-77", "Secret words", "zzqx"):
            self.assertNotIn(secret, json.dumps(found))

    def test_a_write_that_fails_is_said_once_and_tried_after_the_next_hour(self):
        note, tried, footers = self.store.note, [], []

        def full(repo, key, kind, /, **fields):
            if kind != "board_timing":
                return note(repo, key, kind, **fields)
            tried.append(fields)
            if len(tried) == 1:
                raise OSError(28, "No space left on device")
            return note(repo, key, kind, **fields)

        def footer():
            footers.append(" ".join(texts(self.board.note(159))))

        with mock.patch.object(self.store, "note", full):
            self.loop((curses.KEY_DOWN, HOUR), (curses.ERR, 0), (curses.ERR, 0), (curses.ERR, 0), (ord("q"), 0), seen=footer)
            self.assertEqual(len(tried), 1)  # not on each draw
            self.assertIn("No space left on device", footers[1])
            self.loop((curses.ERR, HOUR), (ord("q"), 0))
        self.assertEqual(len(tried), 2)
        self.assertEqual(self.logged()[0]["keys"], 1)  # the times were kept

    def test_a_press_that_waits_for_its_release_is_no_key_of_its_own(self):
        took = []
        with mock.patch.object(self.board.timing, "took", lambda tab, kind, seconds: took.append((tab, kind))):
            self.board.timed_mouse(3, 5, curses.BUTTON1_PRESSED, 159)
            self.board.timed_mouse(30, 5, curses.REPORT_MOUSE_POSITION, 159)
            self.assertEqual(took, [])
            self.board.timed_mouse(3, 5, curses.BUTTON1_RELEASED, 159)
            self.assertEqual(took, [("Now", "keys")])
            self.board.regions = [(1, 0, 10, f"tab:{BACKLOG}")]
            self.board.timed_mouse(3, 1, curses.BUTTON1_PRESSED, 159)
        self.assertEqual(took[-1], ("Backlog", "keys"))

    def test_a_pointer_move_or_a_release_with_no_drag_is_no_key(self):
        took = []
        with mock.patch.object(self.board.timing, "took", lambda tab, kind, seconds: took.append((tab, kind))):
            self.board.timed_mouse(3, 5, curses.REPORT_MOUSE_POSITION, 159)
            self.board.timed_mouse(3, 5, curses.BUTTON1_RELEASED, 159)
            self.assertEqual(took, [])
            self.board.timed_mouse(3, 5, curses.BUTTON5_PRESSED, 159)
        self.assertEqual(took, [("Now", "keys")])


if __name__ == "__main__":
    unittest.main()
