import isolation  # noqa: F401
import collections
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine import Engine  # noqa: E402,F401
from workshop.board import TAB_KEY, Board  # noqa: E402
from workshop import board as board_module, usage  # noqa: E402
from workshop.boardview import Standing, moved_at  # noqa: E402
from workshop.features import asks  # noqa: E402
from workshop.store import Log, Store  # noqa: E402
from board_fakes import event, run  # noqa: E402
from test_board_keys import Screen  # noqa: E402

RUNS, EVENTS = 150, 20000


def fake_engine(store):
    engine = mock.Mock(store=store, **{"queue_place.return_value": 0, "reviewable.return_value": False, "review_ready.return_value": False, "delivered.return_value": False, "handover.return_value": "", "budget.return_value": None})
    engine.throttle.hold_new.return_value = ""
    engine.throttle.pace.return_value = {"5h": (10, 3600)}
    return engine


def lines_of(events):
    return "".join(json.dumps(e) + "\n" for e in events)


class Reading(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "events.jsonl"
        self.log = Log(self.path)

    def same_as_full_read(self):
        self.assertEqual(self.log.read(), Store(self.path.parent).history())

    def test_a_grown_log_parses_only_the_new_lines(self):
        self.path.write_text(lines_of([event("a", str(n)) for n in range(50)]))
        self.log.read()
        with self.path.open("a") as out:
            out.write(lines_of([event("b", "x"), event("b", "y")]))
        with mock.patch("workshop.store.json.loads", wraps=json.loads) as parse:
            self.log.read()
        self.assertEqual(parse.call_count, 2)
        self.same_as_full_read()

    def test_a_shorter_log_is_read_again(self):
        self.path.write_text(lines_of([event("a", str(n)) for n in range(5)]))
        self.log.read()
        self.path.write_text(lines_of([event("a", "9")]))
        self.same_as_full_read()
        self.assertEqual(len(self.log.events), 1)

    def test_a_rewrite_of_the_same_size_is_read_again(self):
        self.path.write_text(lines_of([event("a", "1"), event("a", "2")]))
        self.log.read()
        self.path.write_text(lines_of([event("b", "1"), event("b", "2")]))
        self.same_as_full_read()
        self.assertEqual({e["type"] for e in self.log.events}, {"b"})

    def test_a_replaced_file_is_read_again(self):
        self.path.write_text(lines_of([event("a", "1")]))
        self.log.read()
        other = self.path.with_name("other")
        other.write_text(lines_of([event("c", "1"), event("c", "2")]))
        other.replace(self.path)
        self.same_as_full_read()
        self.assertEqual(len(self.log.events), 2)

    def test_a_half_line_waits_for_its_end(self):
        whole = json.dumps(event("a", "2"))
        self.path.write_text(lines_of([event("a", "1")]) + whole[:10])
        self.same_as_full_read()
        self.assertEqual(len(self.log.events), 1)
        with self.path.open("a") as out:
            out.write(whole[10:] + "\n")
        self.same_as_full_read()
        self.assertEqual(len(self.log.events), 2)

    def test_a_missing_log_is_empty(self):
        self.assertEqual(self.log.read(), [])

    def test_the_events_of_a_run_come_from_the_index(self):
        mixed = [event("a", "1"), event("a", "2"), event("b", "1", repo="other"), event("c", "1")]
        self.path.write_text(lines_of(mixed) + "not json\n")
        self.log.read()
        for repo, key in {("r", "1"), ("r", "2"), ("other", "1"), ("r", "3")}:
            self.assertEqual(self.log.by_run.get((repo, key), []), [e for e in mixed if (e["repo"], e["key"]) == (repo, key)])

    def test_the_age_of_each_run_matches_one_worked_out_from_the_log(self):
        events = [event("a", "1", at="2026-10-31T10:00:00Z"), event("watching", "1", at="2026-10-31T11:00:00Z"), event("a", "2", at="2026-10-31T09:00:00Z"), event("c", "2", scorer=True, at="2026-10-31T12:00:00Z")]
        shared = moved_at(events)
        runs = [run("1", "finished", landed="merged"), run("2", "finished", landed="merged")]
        args = (runs, [], lambda r: False, events, 5e9)
        self.assertEqual(Standing(*args, last=shared).last, Standing(*args).last)
        self.assertEqual(shared, {("r", "1"): "2026-10-31T10:00:00Z", ("r", "2"): "2026-10-31T09:00:00Z"})


class Drawing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name))
        for n in range(RUNS):
            self.store.save(run(str(n), "working" if n % 3 else "finished"))
        spread = [event("step", str(n % RUNS), state="running", step="plan", at=f"2026-10-31T{n % 24:02d}:00:00Z") for n in range(EVENTS)]
        (self.store.root / "events.jsonl").write_text(lines_of(spread))
        self.board = Board(fake_engine(self.store), {"repos": {}}, lambda: 1.8e9)
        usage.samples(self.store.root)

    def draw(self):
        self.board.draw(Screen(160), collections.defaultdict(int))

    def grow(self):
        with (self.store.root / "events.jsonl").open("a") as out:
            out.write(lines_of([event("step", "1", state="running", step="plan")]))

    def switch(self):
        self.grow()
        self.board.press(TAB_KEY)
        self.board.reload()
        self.draw()

    def test_a_tab_switch_with_a_grown_log_is_quick(self):
        self.switch()  # the first draw pays for imports and cold caches, which a board already open has done

        def cost(act):
            took = []
            for _ in range(3):
                started = time.process_time()
                act()
                took.append(time.process_time() - started)
            return min(took)

        self.assertLess(cost(self.switch), cost(lambda: Log(self.store.root / "events.jsonl").read()))

    def test_a_tab_switch_with_a_grown_log_parses_only_the_new_lines(self):
        path = self.store.root / "events.jsonl"
        before = len(path.read_bytes().splitlines())
        with mock.patch("workshop.store.json.loads", wraps=json.loads) as parse:
            self.switch()
        lines = path.read_bytes().splitlines()
        added = len(lines) - before
        known = set(lines)
        parsed = [text.encode() if isinstance(text, str) else text for text in (call.args[0] for call in parse.call_args_list)]
        self.assertEqual(len([text for text in parsed if text in known]), added)
        self.assertLess(added, 10)

    def test_a_draw_builds_the_list_and_the_standing_once_for_a_tab(self):
        with mock.patch.object(board_module, "Standing", wraps=board_module.Standing) as standing, mock.patch.object(Board, "build", autospec=True, wraps=Board.build) as build:
            self.draw()
            self.assertEqual(standing.call_count, 1)
            self.assertEqual(build.call_count, 1)

    def test_the_numbered_list_is_built_only_where_a_state_file_changed(self):
        self.store.save(run("9999", "wait", reason="Which?"))
        for saved in self.store.all():  # a draw makes the folder a run lacks, which reads as a changed run
            self.store.files(saved)
        with mock.patch("workshop.features.asks.listing", wraps=asks.listing) as listing:
            self.board.reload()
            self.assertEqual(listing.call_count, 1)
            for _ in range(3):  # its own write of the new number is no change
                self.board.press(TAB_KEY)
                self.board.reload()
                self.draw()
            self.assertEqual(listing.call_count, 1)
            self.grow()
            self.board.reload()
            self.assertEqual(listing.call_count, 2)
        self.assertEqual(len(self.store.read(asks.STATE)["rows"]), 1)

    def test_the_panel_in_a_frame_reuses_the_list_and_the_standing(self):
        self.board.framed = {}
        with mock.patch.object(board_module, "Standing", wraps=board_module.Standing) as standing, mock.patch.object(Board, "build", autospec=True, wraps=Board.build) as build:
            self.board.lines(159)
            self.board.panel(159)
        self.assertEqual((standing.call_count, build.call_count), (1, 1))

    def test_the_usage_tab_parses_the_samples_only_when_they_change(self):
        self.board.tab = board_module.USAGE
        path = self.store.root / "usage.jsonl"
        path.write_text(lines_of([{"at": 1.0, "cpu": 1, "ram": 1, "five": 1, "week": 1, "agents": 1}]))
        with mock.patch("workshop.usage._parsed", wraps=usage._parsed) as parsed:
            self.draw()
            self.draw()
            self.assertEqual(parsed.call_count, 1)
            with path.open("a") as out:
                out.write(lines_of([{"at": 2.0, "cpu": 1, "ram": 1, "five": 1, "week": 1, "agents": 1}]))
            self.draw()
            self.assertEqual(parsed.call_count, 2)


if __name__ == "__main__":
    unittest.main()
