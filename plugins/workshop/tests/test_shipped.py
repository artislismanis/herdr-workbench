import isolation  # noqa: F401
import curses
import json
import random
import re
import tempfile
import unittest
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from workshop.board import NOW, OPERATE, SHIPPED, TABS, USAGE, Board  # noqa: E402
from workshop.boardview import columns  # noqa: E402
from workshop.features import shipped  # noqa: E402
from workshop.stats import stats, stats_data  # noqa: E402
from workshop.store import Store  # noqa: E402
from board_fakes import joined, run, texts  # noqa: E402

NOON = datetime(2026, 12, 24, 12, tzinfo=UTC)  # a Thursday, in the week from Monday the 21st
PR = "https://github.com/o/r/pull/{}"


def event(kind, key, days=0, before=0, **fields):
    return {"at": (NOON - timedelta(days=days, minutes=before)).strftime("%Y-%m-%dT%H:%M:%SZ"), "type": kind, "repo": "r", "key": key, **fields}


def spent(key, usd, days=0, before=0):
    return event("spent", key, days, before, step="build", usd=usd, tokens_in=1, tokens_out=1, minutes=1.0)


def delivery(key, number, days=0, usd=1.0, rounds=1):
    return [event("claimed", key, days, 30), *(spent(key, usd / rounds, days, 20) for _ in range(rounds)), event("finished", key, days, 10, pr=PR.format(number), pipeline="ticket"), event("merged", key, days, by="you", approved=True)]


def report(key, usd, kind="swept", **fields):
    return [event("claimed", key, 0, 30), spent(key, usd, 0, 20), event(kind, key, **fields)]


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name))
        self.tools = mock.Mock(**{"open_link.return_value": ""})
        self.engine = mock.Mock(store=self.store, tools=self.tools, **{"reviewable.return_value": False, "review_ready.return_value": False, "handover.return_value": "", "budget.return_value": None, "throttle.hold_new.return_value": "", "throttle.pace.return_value": {}, "choices.return_value": [], "targets.return_value": []})

    def log(self, *events):
        with (self.store.root / "events.jsonl").open("a", encoding="utf-8") as out:
            out.writelines(json.dumps(e) + "\n" for e in events)

    def keep(self, key, title, number):
        one = run(key, "finished", landed="merged", pr=PR.format(number))
        self.store.save(one)
        (self.store.files(one) / "work-item.md").write_text(f"# {key}: {title}\n", encoding="utf-8")

    def board(self):
        board = Board(self.engine, {"repos": {}}, NOON.timestamp)
        board.tab = SHIPPED
        return board

    def view(self, width=120):
        return texts(self.board().lines(width))

    def line(self, name, width=120):
        return next(line for line in self.view(width) if line.startswith(f"  r/{name} "))

    def digest(self):
        lines = self.view()
        return lines[: lines.index("")]


class View(Case):
    def test_the_tab_sits_between_operate_and_usage_and_each_way_in_reaches_it(self):
        self.assertEqual(TABS[OPERATE : USAGE + 1], ("Operate", "Shipped", "Usage"))
        board = self.board()
        self.assertIn("⟳ Operate   ✓ Shipped   ⧖ Usage", board.header(200).text)
        self.assertEqual(columns("✓"), 1)
        for start, key in ((OPERATE, ord("\t")), (USAGE, curses.KEY_BTAB)):
            board.tab = start
            board.press(key)
            self.assertEqual(board.tab, SHIPPED)
        board.tab = NOW
        board.click_action(f"tab:{SHIPPED}")
        self.assertEqual(board.tab, SHIPPED)

    def test_the_digest_counts_each_kind_and_each_week_has_a_heading(self):
        self.log(*delivery("3", 13, days=14), *delivery("4", 14, days=7, usd=2.0), *delivery("1", 11, usd=2.0), *delivery("2", 12, usd=3.0, rounds=3), *report("a", 1.5, "finished", pr="", pipeline="analysis"), *report("sweep-docs-1", 0.5))
        self.assertEqual(self.digest()[:3], ["  This week, from Monday 2026-12-21 UTC", "  Shipped: 2 work items, 1 analysis, 1 sweep", "  Cost: $7.00, 6 rounds"])
        headings = [line.strip("─ ") for line in self.view() if line.startswith("─ ")]
        self.assertEqual(headings, ["Week of 2026-12-21  4 shipped  $7.00", "Week of 2026-12-14  1 shipped  $2.00", "Week of 2026-12-07  1 shipped  $1.00"])
        self.assertRegex(self.line("a"), r"^  r/a +\$1\.50 +1r reported *$")  # both from events alone
        self.assertRegex(self.line("sweep-docs-1"), r"^  r/sweep-docs-1 +\$0\.50 +1r swept *$")

    def test_a_week_starts_on_monday_in_utc(self):
        self.log(*delivery("1", 11, days=3.4), *delivery("2", 12, days=3.6))  # Monday 02:24 and Sunday 21:36
        self.assertIn("  Shipped: 1 work item", self.digest())
        (self.store.root / "events.jsonl").unlink()
        self.log(*delivery("1", 11, days=21), *delivery("2", 12, days=14))  # an empty week gives way to the last with anything
        self.assertEqual(self.digest()[:2], ["  Nothing yet this week. Week of 2026-12-07:", "  Shipped: 1 work item"])

    def test_what_stood_out_is_named_by_each_rule(self):
        self.log(*delivery("1", 11), *delivery("2", 12, rounds=4), *delivery("3", 13, usd=2.5), event("reverted", "1", pr=PR.format(11)))
        self.assertEqual(self.digest()[3:], ["  Dearest, over twice the median: r/3 $2.50", "  Most rounds: r/2, 4", "  Reverted: r/1 #11"])
        (self.store.root / "events.jsonl").unlink()
        self.log(event("finished", "1", 0, 4, pr=PR.format(11)), event("merged", "1"))  # with nothing that stood out, that part is left out
        self.assertEqual(len(self.digest()), 3)

    def test_a_work_item_line_has_its_name_pr_title_cost_rounds_and_place(self):
        self.keep("1", "Merged only", 11)
        self.log(*delivery("1", 11, usd=3.0, rounds=2), *delivery("2", 12), event("deployed", "2", environment="preprod"), *delivery("3", 13), event("deployed", "3", environment="preprod"), event("deployed", "3", environment="prod"))
        self.assertRegex(self.line("1"), r"r/1 #11 Merged only +\$3\.00 +2r merged *$")
        self.assertRegex(self.line("2"), r" preprod *$")
        self.assertRegex(self.line("3"), r" prod *$")

    def test_helper_runs_count_in_the_line_of_their_work_item(self):
        self.log(spent("prep-1", 1.0, 1), *delivery("1", 11), *(spent(key, 1.0) for key in ("ci-11", "conflict-11", "reply-11", "rev-11", "pr-11", "check-1")), spent("prep-a", 1.0, 40), *report("a", 2.0, "finished", pipeline="analysis"))
        self.assertRegex(self.line("a"), r"\$3\.00 +2r reported")  # its preparing counts too
        self.assertEqual(sorted(line.split()[0] for line in self.view() if line.startswith("  r/")), ["r/1", "r/a"])
        self.assertRegex(self.line("1"), r"\$8\.00 +8r ")

    def test_an_empty_log_a_dropped_run_and_a_closed_pr_have_no_line(self):
        self.assertEqual(self.view(), ["  Nothing shipped yet."])
        self.log(spent("1", 1.0), event("dropped", "1"), *delivery("2", 12)[:-1], event("landed", "2", state="closed"))
        self.assertEqual(self.view(), ["  Nothing shipped yet."])

    def test_an_unpriced_round_marks_the_line_the_week_and_the_digest(self):
        self.log(*delivery("1", 11, usd=2.0), spent("1", None))
        self.assertRegex(self.line("1"), r"\$2\.00\+ ")
        self.assertIn("1 shipped  $2.00+", joined(self.board().lines(120)))
        self.assertIn("  Cost: $2.00+, 2 rounds", self.digest())

    def test_no_line_is_wider_than_the_window_and_the_title_is_cut_first(self):
        self.keep("1", "A \x1b[31m title far too long to fit " * 12, 11)
        self.log(*delivery("1", 11, usd=3.0), event("deployed", "1", environment="preprod"), event("reverted", "1", pr=PR.format(11)))
        for width in (56, 80, 160):
            for line in self.view(width):
                self.assertLessEqual(columns(line), width, line)
                self.assertNotIn("\x1b", line)
            self.assertRegex(self.line("1", width), r"r/1 #11 A.*… +\$3\.00 +1r preprod *$")

    def test_enter_opens_the_run_and_o_opens_the_pr(self):
        self.keep("1", "Kept", 11)
        self.log(*delivery("1", 11))
        board = self.board()
        board.press(ord("o"))
        board.press(10)
        self.assertEqual(board.open, ("r", "1"))
        self.assertIn("Kept", joined(board.lines(120)))
        board.press(ord("o"))
        self.assertEqual(self.tools.open_link.call_args_list, [mock.call(PR.format(11))] * 2)

    def test_a_line_with_no_run_file_says_so_and_gives_the_pr(self):
        self.log(*delivery("1", 11))
        board = self.board()
        self.assertIn("r/1 #11", joined(board.lines(120)))
        board.press(10)
        self.assertIn("run file is gone", joined(board.lines(120)))
        self.assertIn(PR.format(11), joined(board.lines(120)))
        board.press(ord("o"))
        self.tools.open_link.assert_called_once_with(PR.format(11))

    def test_slash_filters_by_work_item_pr_or_title(self):
        self.keep("1", "Fix the sidebar " * 10, 11)
        self.log(*delivery("1", 11), *delivery("2", 22))
        for typed, found in (("r/2", ["r/2"]), ("#11", ["r/1"]), ("SIDEBAR", ["r/1"]), ("zzz", [])):
            board = self.board()
            for key in f"/{typed}\n":
                board.press(ord(key))
            self.assertEqual([line.split()[0] for line in texts(board.lines(60)) if line.startswith("  r/")], found, typed)
        self.assertEqual(texts(board.lines(60)), ["  Nothing matches zzz."])
        board.press(27)
        footer = board.footer(200).text
        self.assertIn("/ filter", footer)
        self.assertNotIn("s list", footer)
        board.press(ord("s"))
        self.assertFalse(board.shown)

    def test_the_digest_comes_back_when_the_first_line_is_picked_again(self):
        self.log(*(e for n in range(40) for e in delivery(str(n), n)))
        board = self.board()
        for key in [curses.KEY_DOWN] * 45 + [curses.KEY_UP] * 45:
            board.press(key)
            shown = board.window(board.lines(120), 12)
        self.assertIn("This week", shown[0].text)

    def test_the_keys_walk_to_the_last_line_and_back_with_shared_run_files(self):
        for keys, merges in ((1, 2), (1, 10), (3, 4), (10, 2), (12, 1)):
            (self.store.root / "events.jsonl").unlink(missing_ok=True)
            for n in range(keys):
                self.keep(str(n), "Kept", n)
            self.log(*(e for m in reversed(range(merges)) for n in range(keys) for e in delivery(str(n), 100 * m + n, days=7 * m)))
            for height in (3, 6, 12, 40):
                with self.subTest(keys=keys, merges=merges, height=height):
                    board = self.board()
                    lines = board.lines(120)
                    first = board.window(lines, height)
                    for _ in lines:
                        was, before = board.selected(lines), board.offset
                        board.press(curses.KEY_DOWN)
                        shown = board.window(lines, height)
                        if board.selected(lines) == was:  # past the last pick
                            self.assertEqual(board.offset, min(before + 1, max(0, len(lines) - height)))
                    self.assertEqual(shown[-1], lines[-1])
                    for _ in lines:
                        board.press(curses.KEY_UP)
                        shown = board.window(lines, height)
                    self.assertEqual(shown, first)

    def test_an_unchanged_log_is_not_worked_out_again(self):
        self.log(*delivery("1", 11))
        with mock.patch.object(shipped, "build", wraps=shipped.build) as build:
            board = self.board()
            board.lines(120)
            board.reload()
            board.lines(80)
            self.assertEqual(build.call_count, 1)
            self.log(event("deployed", "1", environment="prod"))
            board.reload()
            self.assertIn(" prod", joined(board.lines(120)))
            self.assertEqual(build.call_count, 2)

    def test_a_long_repo_name_is_cut_before_the_work_item_and_the_pr(self):
        events = [*delivery("DATA-1234", 1234), *delivery("DATA-1235", 1235), *delivery("DATA-1236", 1236, usd=9.0, rounds=3)]
        self.log(*({**e, "repo": "data-platform-pipelines-and-exports"} for e in events))
        for width in range(52, 81):
            lines = self.view(width)
            for number in (1234, 1235, 1236):
                self.assertEqual(sum(f"/DATA-{number} #{number} " in line for line in lines), 1, (width, number))
            self.assertRegex(next(line for line in lines if "Dearest" in line), r"/DATA-1236( |$)")
            self.assertRegex(next(line for line in lines if "Most rounds" in line), r"/DATA-1236(,|$)")
            self.assertLessEqual(max(map(columns, lines)), width)

    def test_the_dearest_line_drops_words_before_it_cuts_the_work_item(self):
        events = [*delivery("DATA-1234", 1234), *delivery("DATA-1235", 1235), *delivery("DATA-1236", 1236, usd=1234.56)]
        self.log(*({**e, "repo": "data-platform-pipelines-and-exports"} for e in events))
        for width in range(52, 81):
            found = next(line for line in self.view(width) if "Dearest" in line)
            self.assertRegex(found, r"/DATA-1236( |$)", width)
            self.assertEqual("over twice the median" in found, width > 52, width)

    def test_reverts_with_no_room_end_the_list_after_a_whole_number(self):
        self.log(*(e for n in range(1240, 1252) for e in (*delivery(str(n), n), event("reverted", str(n), pr=PR.format(n)))))
        self.assertRegex(next(line for line in self.view(52) if "Reverted" in line), r"^  Reverted: (#\d{4}, )+…$")
        self.assertIn("  Reverted: …", self.view(13))
        self.view(5)  # no room at all still draws

    def test_the_detail_with_no_run_file_keeps_the_work_item(self):
        self.log(*({**e, "repo": "data-platform-pipelines-and-exports"} for e in delivery("DATA-1234", 1234)))
        board = self.board()
        board.lines(120)
        board.press(10)
        for width in (40, *range(52, 81)):
            self.assertRegex(board.lines(width)[0].text, r"/DATA-1234 ─*$", width)

    def test_a_long_link_in_the_detail_does_not_split_the_pr_number(self):
        url = "https://github.com/o/data-platform-pipelines-and-exports/pull/5678"
        self.log(*({**e, "pr": url} if "pr" in e else e for e in delivery("DATA-1234", 5678)))
        board = self.board()
        board.lines(120)
        board.press(10)
        for width in range(52, 81):
            self.assertTrue(any("5678" in line for line in texts(board.lines(width))), width)

    def test_a_revert_is_in_the_digest_of_the_week_it_was_seen(self):
        self.log(*delivery("0", 10, days=14), event("reverted", "0", 10, pr=PR.format(10)), *delivery("1", 11, days=7), *delivery("2", 12), event("reverted", "1", pr=PR.format(11)))
        self.assertEqual(self.digest()[3:], ["  Reverted: r/1 #11"])

    def test_a_revert_shows_where_nothing_has_shipped_since(self):
        self.log(*delivery("1", 11, days=7), event("reverted", "1", pr=PR.format(11)))
        self.assertEqual(self.digest()[0], "  Nothing yet this week. Week of 2026-12-14:")
        self.assertEqual(self.digest()[3:], ["  Reverted: r/1 #11"])

    def test_lines_level_on_rounds_are_not_named(self):
        self.log(*delivery("1", 11), *delivery("2", 12))
        self.assertEqual(self.digest()[2:], ["  Cost: $2.00, 2 rounds"])

    def test_one_round_is_not_plural(self):
        self.log(*delivery("1", 11))
        self.assertEqual(self.digest()[2:], ["  Cost: $1.00, 1 round"])


def generated(seed):
    """A log of work items, some restarted or merged twice, analysis runs, sweeps and their helpers. Costs are quarters, so sums print exactly."""
    pick = random.Random(seed)
    events, expected, clock = [], [], NOON - timedelta(days=30)

    def add(kind, key, **fields):
        nonlocal clock
        clock += timedelta(minutes=pick.randrange(1, 600))
        events.append({"at": clock.strftime("%Y-%m-%dT%H:%M:%SZ"), "type": kind, "repo": "r", "key": key, **fields})
        return events[-1]

    def spend(key):
        for _ in range(pick.randrange(3)):
            add("spent", key, step="build", usd=pick.choice((None, 0.25, 0.5, 2.0)), tokens_in=1, tokens_out=1, minutes=1.0)

    for _ in range(pick.randrange(1, 25)):
        kind, digit = pick.choice(("ticket", "analysis", "sweep")), pick.randrange(6)
        key, number, ended = f"sweep-docs-{digit}" if kind == "sweep" else str(digit), digit + 10, pick.random() < 0.8
        spend(f"prep-{key}")
        add("claimed", key)
        spend(key)
        if kind == "ticket":
            add("finished", key, pr=PR.format(number), pipeline="ticket")
            for _ in range(pick.choice((1, 1, 2)) if ended else 0):
                spend(key)
                expected.append(add("merged", key))
        elif ended:
            expected.append(add("swept", key) if kind == "sweep" else add("finished", key, pr="", pipeline="analysis"))
        if not ended:
            add("dropped", key)
        for helper in pick.sample((f"ci-{number}", f"conflict-{number}", f"reply-{number}", f"rev-{number}", f"pr-{number}", f"check-{key}", key), 3):
            spend(helper)
    return events, expected


class Rules(Case):
    def test_each_merge_analysis_and_sweep_is_on_one_line_and_each_spend_counts_once(self):
        twice = 0
        for seed in range(300):
            events, expected = generated(seed)
            lines = shipped.delivered(events)
            self.assertEqual(Counter(id(one.event) for one in lines), Counter(map(id, expected)), seed)
            self.assertLessEqual(set(Counter(id(e) for one in lines for e in one.spent).values()), {1}, seed)
            twice += any(n > 1 for n in Counter(e["key"] for e in expected if e["type"] == "merged").values())
        self.assertGreater(twice, 0)

    def test_the_cost_of_a_week_is_the_sum_of_its_lines(self):
        for seed in range(40):
            (self.store.root / "events.jsonl").unlink(missing_ok=True)
            self.log(*generated(seed)[0])
            weeks = []
            for line in self.view():
                if line.startswith(("─ ", "  r/")):
                    usd = float(re.search(r"\$([\d.]+)", line)[1])
                    if line.startswith("─ "):
                        weeks.append([usd, 0.0])
                    else:
                        weeks[-1][1] += usd
            self.assertEqual([heading for heading, _ in weeks], [summed for _, summed in weeks], seed)

    def test_stats_leaves_the_wider_fold_out_of_its_figures(self):
        log = [*delivery("1", 11, usd=2.0), spent("rev-11", 4.0), spent("check-1", 8.0)]
        before = stats(log), stats_data(log)
        shipped.delivered(log)
        self.assertEqual((stats(log), stats_data(log)), before)
        self.assertIn("  2026-12: 1 PRs merged, $2.00 each", before[0])
        self.assertEqual([before[1]["by_ticket"][name]["usd"] for name in ("r/1", "r/rev-11", "r/check-1")], [2.0, 4.0, 8.0])
