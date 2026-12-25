import isolation  # noqa: F401
import collections
import json
import os
import random
import tempfile
import time
import unicodedata
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from workshop.events import logged_as
from workshop import board as board_module, throttle  # noqa: E402
from workshop.board import DELIVERY, NOW, REVIEW, SHIPPED, TABS, USAGE, Board  # noqa: E402
from workshop.boardview import Line, Span, clean, columns, live, pr_rows  # noqa: E402
from workshop.features import shipped  # noqa: E402
from workshop.store import FOCUS, Store  # noqa: E402
from board_fakes import joined, pr, run, texts  # noqa: E402
from test_board_keys import Screen  # noqa: E402
from test_board_scale import fake_engine  # noqa: E402

THURSDAY = datetime(2026, 12, 24, 12, 20, tzinfo=UTC)  # in the week from Monday the 21st
URL = "https://github.com/o/r/pull/{}"
OWN = ("board_ask", "board_session", "board_timing")


def stamped(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


class World(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name))
        self.now = THURSDAY.timestamp()
        self.engine = fake_engine(self.store)
        self.engine.choices.return_value, self.engine.targets.return_value = [], []
        self.writes = 0

    def touched(self, path):
        """Gives a file a time of its own, as two writes in a row can share one, which the board reads as no change."""
        self.writes += 1
        os.utime(path, ns=(self.writes, self.writes))

    def own_event(self, kind):
        """As the board logs it: an ask under its run, and the rest under `workshop` and `board`."""
        self.log(kind, what="tab") if kind == "board_ask" else self.log(kind, "board", repo="workshop", what="tab")

    def log(self, kind, key="1", days=0, repo="r", **fields):
        at = stamped(datetime.fromtimestamp(self.now, UTC) - timedelta(days=days))
        with (self.store.root / "events.jsonl").open("a", encoding="utf-8") as out:
            out.write(json.dumps({"at": at, **logged_as(kind), "repo": repo, "key": key, **fields}) + "\n")
        self.touched(self.store.root / "events.jsonl")

    def keep(self, key, stands="finished", title="A title", **fields):
        one = run(key, stands, **fields)
        self.store.save(one)
        (self.store.files(one) / "work-item.md").write_text(f"# {key}: {title}\n", encoding="utf-8")
        self.touched(self.store.root / "runs")
        return one

    def shipped(self, key, number, usd=1.0, days=0):
        self.log("claimed", key, days)
        self.log("spent", key, days, step="build", usd=usd, tokens_in=1, tokens_out=1, minutes=1.0)
        self.log("finished", key, days, pr=URL.format(number), pipeline="ticket")
        self.log("merged", key, days, by="you", approved=True)

    def snapshot(self, *prs):
        self.store.write("board.json", {"prs": {"items": list(prs), "error": "", "polled_at": self.now}, "repos": {}})

    def board(self, tab=NOW):
        board = Board(self.engine, {"repos": {}}, lambda: self.now)
        board.tab = tab
        return board

    def draw(self, board):
        board.draw(Screen(160), collections.defaultdict(int))

    def filled(self, count=12):
        for n in range(count):
            status = ("finished", "wait", "working", "stop")[n % 4]
            self.keep(str(n), status, f"Work item {n}", pr=URL.format(n) if n % 2 == 0 else "", reason="Which way?")
            self.log("wait" if status in ("wait", "stop") else "step", str(n), 40 if n % 3 == 0 else 1, step="plan", state="running")
        self.shipped("90", 90)
        self.snapshot(*(pr(URL.format(n)) for n in range(count)))


class OneDraw(World):
    def test_each_tab_measures_each_text_once_and_builds_its_choices_once(self):
        self.filled()
        board = self.board()
        for tab in range(len(TABS)):
            board.tab = tab
            columns.cache_clear()
            with self.subTest(TABS[tab]), mock.patch.object(board_module, "picks", wraps=board_module.picks) as picks:
                self.draw(board)
                found = columns.cache_info()
                self.assertGreater(found.misses, 0)
                self.assertEqual(found.misses, found.currsize)  # none measured twice
                self.assertEqual(picks.call_count, 1)

    def test_a_list_built_afresh_gets_its_own_choices(self):
        board = self.board()
        one, two = [Line([Span("a", "", ("r", "1"))])], [Line([Span("b", "", ("r", "2"))])]
        self.assertEqual(board.choices(one), [("r", "1")])
        self.assertEqual(board.choices(two), [("r", "2")])
        self.assertEqual(board.choices([*one, *two]), [("r", "1"), ("r", "2")])

    def test_now_and_review_pass_over_the_runs_no_more_often_for_more_rows(self):
        class Counted(list):
            passes = 0

            def __iter__(self):
                self.passes += 1
                return super().__iter__()

        def passes(tab, count):
            self.setUp()
            for n in range(count):
                self.keep(f"reply-{n}", "wait", pr=URL.format(n), reason="?")
            self.snapshot(*(pr(URL.format(n)) for n in range(count)))
            board = self.board(tab)
            board.runs = Counted(board.runs)
            self.draw(board)
            return board.runs.passes

        for tab in (NOW, REVIEW):
            with self.subTest(TABS[tab]):
                self.assertEqual(passes(tab, 4), passes(tab, 40))

    def test_a_second_draw_counts_no_whole_hour_of_a_wait_again(self):
        self.filled()
        board = self.board()
        throttle._whole_hours.cache_clear()
        self.draw(board)
        first = throttle._whole_hours.cache_info().misses
        self.assertGreater(first, 0)
        self.now += 60
        self.draw(board)
        self.assertEqual(throttle._whole_hours.cache_info().misses, first)

    def test_a_title_is_read_again_only_where_its_brief_changes(self):
        one = self.keep("1", "working", "Old words")
        board = self.board(DELIVERY)
        self.assertIn("Old words", joined(board.lines(160)))
        real, read = Path.read_text, []

        def counted(path, *args, **kwargs):
            read.extend([path] * (path.name == "work-item.md"))
            return real(path, *args, **kwargs)

        with mock.patch.object(Path, "read_text", counted):
            board.lines(160)
            self.assertEqual(read, [])
            (self.store.files(one) / "work-item.md").write_text("# 1: Newer words\n", encoding="utf-8")
            self.assertIn("Newer words", joined(board.lines(160)))
        (self.store.files(one) / "work-item.md").unlink()
        self.assertNotIn("Newer words", joined(board.lines(160)))


def old_columns(text):
    return sum(0 if unicodedata.combining(c) else 2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def old_clean(text):
    return "".join(c if c.isprintable() else "" if unicodedata.category(c) == "Cf" else " " for c in text)


def old_working(start, end, hours):
    total, at = 0.0, max(start, end - 30 * 86400)
    while at < end:
        moment = datetime.fromtimestamp(at)
        step = min(end, (moment.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)).timestamp())
        first, last = hours.get(("mon", "tue", "wed", "thu", "fri", "sat", "sun")[moment.weekday()], (0, 0))
        if first <= moment.hour < last:
            total += step - at
        at = step
    return total


def old_run_for(runs, ref):
    found = [r for r in runs if ref in ((r.repo, r.key), ("#pr", r.pr))]
    return next((r for r in found if r.on_a_pr and not r.landed), found[0] if found else None)


def old_pr_rows(runs, items, reviewable):
    drafts = {r.pr for r in runs if reviewable(r)}
    return [p for p in items if ((found := old_run_for(runs, ("#pr", p["url"]))) and found.on_a_pr and live(found)) or (p["url"] not in drafts and (p["state"] != "draft" or (p["mine"] and not found)))]


class SameAsBefore(unittest.TestCase):
    def test_columns_and_clean_give_what_a_look_at_each_character_gives(self):
        chance = random.Random(1200)
        alphabet = [*map(chr, range(128)), "中", "Ａ", "é", "\u0301", "\u200b", "\u200d", "\u00a0", "…", "─", "🙂", "\ud800", "한"]
        cases = ["", "plain", "中文", "e\u0301", "\x07", "a\tb", "\u200b", *("".join(chance.choices(alphabet, k=chance.randrange(30))) for _ in range(3000))]
        for text in cases:
            self.assertEqual(columns(text), old_columns(text), repr(text))
            self.assertEqual(clean(text), old_clean(text), repr(text))

    def zone(self, name):
        patched = mock.patch.dict(os.environ, {"TZ": name})
        patched.start()
        self.addCleanup(time.tzset)
        self.addCleanup(patched.stop)
        time.tzset()
        for kept in (throttle._hour, throttle._whole_hours):
            kept.cache_clear()
            self.addCleanup(kept.cache_clear)

    def test_working_agrees_with_an_hour_by_hour_count(self):
        chance = random.Random(1200)
        days = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

        def hours():
            spans = {day: sorted(chance.sample(range(25), 2)) for day in chance.sample(days, chance.randrange(8))}
            return chance.choice([throttle.hours_of({}), {day: (0, 24) for day in days}, {day: (first, last) for day, (first, last) in spans.items()}])

        for name, changes in (("Europe/London", ("2026-03-29T01:00", "2026-10-25T01:00")), ("Australia/Lord_Howe", ("2026-04-04T15:00", "2026-10-03T15:30")), ("Asia/Kolkata", ("2026-06-01T00:00",))):
            self.zone(name)
            near = [datetime.fromisoformat(at).replace(tzinfo=UTC).timestamp() for at in changes]
            for _ in range(250):
                start = chance.choice(near) + chance.choice((chance.uniform(-7200, 7200), chance.uniform(-40 * 86400, 5 * 86400), -3600 * chance.randrange(48)))
                end = start + chance.choice((chance.uniform(0, 3599), chance.uniform(0, 3 * 86400), chance.uniform(30 * 86400, 45 * 86400), -chance.uniform(0, 7200), 3600.0 * chance.randrange(72), 0.0))
                found = hours()
                for later in (end, end + chance.uniform(0, 90)):  # the second is answered from what was kept
                    self.assertEqual(throttle.working(start, later, found), old_working(start, later, found), (name, start, later, found))

    def test_the_prs_listed_match_a_full_scan_of_the_runs_for_each(self):
        chance = random.Random(1200)
        for _ in range(600):
            urls = [URL.format(n) for n in range(chance.randrange(1, 5))]
            runs = [run(chance.choice(("", "reply-", "rev-")) + str(n), chance.choice(("working", "finished", "wait")), pr=chance.choice([*urls, ""]), landed=chance.choice(("", "", "merged"))) for n in range(chance.randrange(8))]
            items = [pr(url, mine=chance.random() < 0.5, state=chance.choice(("draft", "needs review"))) for url in [*urls, "none"]]
            ready = {r.key for r in runs if chance.random() < 0.4}
            self.assertEqual(pr_rows(runs, items, lambda r: r.key in ready), old_pr_rows(runs, items, lambda r: r.key in ready))


class RunOf(World):
    def test_it_picks_what_a_full_scan_picks(self):
        for key, fields in (("1", {"pr": URL.format(1)}), ("reply-1", {"pr": URL.format(1), "replying": True}), ("2", {})):
            self.keep(key, **fields)
        board = self.board()
        for ref, key in ((("r", "2"), "2"), (("#pr", URL.format(1)), "reply-1"), (("#pr", URL.format(9)), None), (None, None)):
            found = board.run_of(ref)
            self.assertEqual(found and found.key, key, ref)
            self.assertEqual(found, old_run_for(board.runs, ref))


class OwnEvents(World):
    def setUp(self):
        super().setUp()
        self.keep("1", "wait", reason="?")
        self.log("wait")
        self.kept = self.board()
        self.kept.reload()

    def reads(self):
        """What the next reload loads and works out."""
        with mock.patch.object(self.store, "all", wraps=self.store.all) as loaded, mock.patch.object(self.store, "read", wraps=self.store.read) as state, mock.patch.object(board_module, "moved_at", wraps=board_module.moved_at) as moved:
            self.assertTrue(self.kept.reload())
        return loaded.call_count, state.call_count, moved.call_count

    def test_the_boards_own_events_are_taken_in_and_no_more(self):
        for kind in OWN:
            with self.subTest(kind):
                before = len(self.kept.events)
                self.own_event(kind)
                self.assertEqual(self.reads(), (0, 0, 0))
                self.assertEqual(len(self.kept.events), before + 1)
        self.assertFalse(self.kept.reload())

    def test_another_event_beside_them_gets_a_full_read(self):
        self.own_event("board_session")
        self.log("step", state="running", step="plan")
        self.own_event("board_timing")
        _, state, moved = self.reads()
        self.assertGreater(state, 0)
        self.assertEqual(moved, 1)

    def test_another_state_file_changed_at_the_same_time_gets_a_full_read(self):
        self.own_event("board_session")
        self.store.write("skipped.json", {})
        self.assertEqual(self.reads()[2], 1)

    def test_a_shorter_or_replaced_log_gets_a_full_read(self):
        path = self.store.root / "events.jsonl"
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        path.write_text(lines[0], encoding="utf-8")
        self.assertEqual(self.reads()[2], 1)
        other = path.with_name("saved")
        other.write_text(path.read_text(encoding="utf-8") + json.dumps({"at": stamped(THURSDAY), "type": "board_session", "repo": "workshop", "key": "board"}) + "\n", encoding="utf-8")
        other.replace(path)
        self.assertEqual(self.reads()[2], 1)

    def test_a_notification_behind_a_card_opens_after_your_own_answer(self):
        self.kept.tab = DELIVERY
        self.kept.asking = object()
        self.store.write(FOCUS, {"ref": ["r", "1"], "at": 5.0})
        self.kept.reload()
        self.kept.asking = None
        self.log("board_ask", what="peeked")
        self.kept.reload()
        self.assertEqual((self.kept.tab, self.kept.picked), (NOW, ("r", "1")))


class KeptFigures(World):
    def calls(self, board, times=3):
        with mock.patch.object(shipped, "build", wraps=shipped.build) as build, mock.patch.object(board_module, "log_figures", wraps=board_module.log_figures) as figures:
            for _ in range(times):
                board.reload()
                for tab in (SHIPPED, USAGE):
                    board.tab = tab
                    self.draw(board)
        return build.call_count, figures.call_count

    def test_they_are_worked_out_once_until_the_log_or_the_hour_changes(self):
        self.shipped("1", 11)
        board = self.board()
        self.assertEqual(self.calls(board), (1, 1))
        self.own_event("board_session")
        self.assertEqual(self.calls(board), (0, 0))
        self.log("step", state="running", step="plan")
        self.assertEqual(self.calls(board), (1, 1))
        self.now += 3600
        self.assertEqual(self.calls(board), (1, 1))

    def test_today_and_the_week_turn_over_with_no_new_event(self):
        self.now = datetime(2026, 12, 27, 23, 59, tzinfo=UTC).timestamp()  # a Sunday
        self.shipped("1", 11, usd=3.0)
        board = self.board(SHIPPED)
        self.assertIn("This week, from Monday 2026-12-21", joined(board.lines(120)))
        board.tab = USAGE
        self.assertIn("$3.00", next(line for line in texts(board.lines(120)) if "Today" in line))
        self.now += 120
        self.assertIn("$0.00", next(line for line in texts(board.lines(120)) if "Today" in line))
        board.tab = SHIPPED
        self.assertIn("Nothing yet this week", joined(board.lines(120)))

    def test_the_limits_and_new_samples_stay_live(self):
        self.shipped("1", 11)
        board = self.board(USAGE)
        self.assertIn(" 10% used", joined(board.lines(120)))
        self.engine.throttle.pace.return_value = {"5h": (55, 1800)}
        with (self.store.root / "usage.jsonl").open("w", encoding="utf-8") as out:
            out.write(json.dumps({"at": self.now - 60, "cpu": 1.0, "ram": 1.0, "five": 1, "week": 1, "agents": 7}) + "\n")
        shown = joined(board.lines(120))
        self.assertIn(" 55% used", shown)
        self.assertIn("7 agents at once", shown)

    def test_the_filter_the_width_and_a_gone_run_file_take_effect_at_once(self):
        one = self.keep("1", title="Kept words", landed="merged", pr=URL.format(11))
        self.shipped("1", 11)
        self.shipped("2", 12)
        board = self.board(SHIPPED)
        line = next(line for line in board.lines(120) if "r/1 " in line.text)
        self.assertEqual(line.spans[0].action, ("r", "1"))
        self.assertEqual(max(columns(text) for text in texts(board.lines(70))), 70)
        board.filter = "r/2"
        self.assertNotIn("r/1 ", joined(board.lines(120)))
        board.filter = ""
        (self.store.files(one) / "work-item.md").write_text("# 1: Edited by hand\n", encoding="utf-8")
        self.assertIn("Edited by hand", joined(board.lines(120)))  # no event and no reload
        self.store.path(one.repo, one.key).unlink()
        self.touched(self.store.root / "runs")
        board.reload()
        shown = next(line for line in board.lines(120) if "r/1 " in line.text)
        self.assertEqual(shown.spans[0].action[0], shipped.GONE)
        self.assertNotIn("Edited by hand", shown.text)


class NothingKeptOutlivesItsSource(World):
    """A board left open shows what one opened now would show, whatever has changed under it. No run here waits on you, as a decision is dated when the board first numbers it."""

    def shown(self, board):
        found = {}
        for tab in (NOW, DELIVERY, REVIEW, SHIPPED, USAGE):
            board.tab = tab
            found[TABS[tab]] = texts(board.lines(140))
        return found

    def test_after_any_run_of_changes(self):
        chance = random.Random(1200)
        for n in range(8):
            self.keep(str(n), pr=URL.format(n) if n % 2 == 0 else "")
        self.shipped("90", 90)
        self.snapshot(*(pr(URL.format(n), move="others") for n in range(8)))
        kept = self.board()

        def event():
            self.log(chance.choice(("step", "spent")), str(chance.randrange(8)), step="plan", state="running", usd=1.0, tokens_in=1, tokens_out=1, minutes=1.0)

        def merge():
            self.shipped(str(chance.randrange(20)), chance.randrange(100), usd=chance.randrange(1, 9))

        def brief():
            key = str(chance.randrange(8))
            if (folder := self.store.root / "runs" / f"r--{key}").exists():
                (folder / "work-item.md").write_text(f"# {key}: {'word ' * chance.randrange(1, 9)}中\n", encoding="utf-8")
                self.touched(folder / "work-item.md")

        def save():
            key = str(chance.randrange(8))
            self.keep(key, chance.choice(("finished", "working")), f"Saved {chance.randrange(99)}", pr=chance.choice(("", URL.format(key))))
            self.log("step", key, step="plan", state="running")  # workshop logs what it does where it saves a run

        def gone():
            self.store.path("r", str(chance.randrange(8))).unlink(missing_ok=True)
            self.touched(self.store.root / "runs")

        def later():
            self.now += 3600 * chance.randrange(1, 60)

        def own():
            self.own_event(chance.choice(OWN))

        for turn in range(60):
            change = chance.choice((event, merge, brief, save, gone, later, own, own))
            change()
            kept.reload()
            seen = self.shown(kept)
            fresh = self.board()
            self.assertEqual(seen, self.shown(fresh), (turn, change.__name__))
            kept.reload()  # takes in what the fresh board wrote, so the next change is judged alone


if __name__ == "__main__":
    unittest.main()
