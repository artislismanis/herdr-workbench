import isolation  # noqa: F401
import collections
import curses
import dataclasses
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import board as boards  # noqa: E402
from workshop.backlog import SNAPSHOT  # noqa: E402
from workshop.board import BACKLOG, DELIVERY, MESSAGE_SECONDS, NOTE_ROWS, NOW, OPERATE, RELEASE_WAIT, REVIEW, USUAL, WHEEL, Ask, Board  # noqa: E402
from workshop.boardview import backlog, waiting, columns, deliveries, drill, refs  # noqa: E402
from workshop.engine import APPROVALS, Engine  # noqa: E402
from workshop.engine_base import BASES  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.store import FOCUS, SIZING, Run, Store  # noqa: E402
from board_fakes import PIPELINE, Pasted, WIDE, joined, pr, run, texts  # noqa: E402


class Backlog(unittest.TestCase):
    snapshot = {"repos": {"r": {"polled_at": 1.0, "error": "", "items": [
        {"key": "1", "title": "New one", "url": "", "column": "new"},
        {"key": "2", "title": "Ready", "url": "", "column": "designed"},
        {"key": "3", "title": "Queued", "url": "", "column": "queued"},
        {"key": "4", "title": "Started", "url": "", "column": "queued"},
    ]}}}

    def test_counts_by_stage_and_leaves_out_started_work_items(self):
        lines = joined(backlog(self.snapshot, {}, lambda repo, key: key == "4", WIDE))
        self.assertIn("Next, in order 1", lines)
        self.assertIn("Planned 0", lines)
        self.assertNotIn("Started", lines)

    def listed(self, items, width=WIDE, skipped=None, **options):
        return texts(backlog({"repos": {"r": {"error": "", "items": [{"url": "", "column": "new"} | item for item in items]}}}, skipped or {}, lambda repo, key: False, width, **options))

    def test_each_work_item_has_its_own_row_under_the_queue_first(self):
        for width in (WIDE, 60):
            lines = texts(backlog(self.snapshot, {}, lambda repo, key: False, width))
            self.assertEqual([line.strip("─ ") for line in lines if line.startswith("─ ")], ["Next, in order 2", "Designed 1", "Planned 0", "New 1"])
            self.assertEqual([line.split()[-2:] for line in lines if "r/" in line], [["r/3", "Queued"], ["r/4", "Started"], ["r/2", "Ready"], ["New", "one"]])

    def test_a_title_of_a_hundred_characters_is_whole_on_a_wide_window(self):
        title = "x" * 100
        self.assertIn(title, "\n".join(self.listed([{"key": "1", "title": title}])))
        self.assertIn(title, "\n".join(self.listed([{"key": "1", "title": title}], skipped={"r/1": "blocked " * 20})))

    def test_a_long_title_is_cut_and_the_number_size_and_risk_stay(self):
        items = [{"key": "1160", "title": "A long title " * 20, "column": "queued", "size": "M", "risk": "medium"}]
        for width in (80, 56):
            for skipped in ({}, {"r/1160": "blocked by another work item " * 10}):
                with self.subTest(width=width, skipped=bool(skipped)):
                    row = self.listed(items, width, skipped)[1]
                    self.assertRegex(row, r"^ 1  r/1160  A long.*…  M  medium$")
                    self.assertLess(columns(row), width)
                    self.assertEqual("  skipped" in row, bool(skipped))

    def test_a_long_repo_name_is_cut_before_the_number_of_its_work_item(self):
        items = [{"key": "DE-1234", "title": "A title", "url": "", "column": "new", "size": "M", "risk": "low"}]
        (row,) = [line for line in texts(backlog({"repos": {"data-platform-pipelines": {"error": "", "items": items}}}, {}, lambda repo, key: False, 80)) if "A title" in line]
        self.assertRegex(row, r"^  data-platform-.*…/DE-1234  A title .*M  low *$")

    def test_a_wide_letter_leaves_the_size_and_risk_in_line(self):
        rows = self.listed([{"key": "1", "title": "漢字" * 60, "size": "S", "risk": "low"}, {"key": "2", "title": "short", "size": "L", "risk": "high"}], 80)
        found = [row for row in rows if "r/" in row]
        self.assertEqual(columns(found[0]), columns(found[1]))

    def test_a_work_item_saved_without_a_size_or_risk_leaves_them_blank(self):
        rows = self.listed([{"key": "1", "title": "one"}, {"key": "2", "title": "two", "risk": "low"}])
        self.assertEqual([row.split() for row in rows if "r/" in row], [["r/1", "one"], ["r/2", "two", "low"]])

    def test_the_queue_is_in_the_order_work_starts(self):
        """Every repo's priority work items first, then repo by repo, each by its queue. Those with no place yet go last, in the order the source lists them."""
        queue = {"a": ["3", "1", "2"], "b": ["7"]}
        item = lambda key, **more: {"key": key, "title": f"t{key}", "url": "", "column": "queued"} | more  # noqa: E731
        snapshot = {"repos": {"a": {"error": "", "items": [item("10"), item("9"), item("2", priority=True), item("1"), item("3")]}, "b": {"error": "", "items": [item("8", priority=True), item("7")]}}}
        place = lambda repo, key: queue[repo].index(key) if key in queue[repo] else len(queue[repo])  # noqa: E731
        rows = [line.split()[:2] for line in texts(backlog(snapshot, {}, lambda repo, key: False, WIDE, place)) if "/" in line]
        self.assertEqual(rows, [[str(n), work_item] for n, work_item in enumerate(("a/2", "b/8", "a/3", "a/1", "a/10", "a/9", "b/7"), 1)])

    def test_a_filter_keeps_a_queued_work_items_number(self):
        items = [{"key": key, "title": f"title {key}", "column": "queued"} for key in ("1", "2", "3")]
        lines = self.listed(items, keep="title 3")
        self.assertEqual((lines[0].strip("─ "), lines[1].split()[:2]), ("Next, in order 1", ["3", "r/3"]))

    def test_a_work_item_in_a_talk_that_was_skipped_says_both(self):
        text = joined(backlog(self.snapshot, {"r/3": "held"}, lambda repo, key: False, WIDE, preparing={"r/3": run("prep-3", preparing=True, your_turn=True)}))
        self.assertIn("Queued  held  skipped: held", text)

    def test_shows_why_a_queued_work_item_was_skipped(self):
        for width in (WIDE, 60):
            self.assertIn("skipped: last edited", joined(backlog(self.snapshot, {"r/3": "last edited by them"}, lambda repo, key: False, width)))

    def test_a_work_item_being_prepared_shows_what_it_needs_and_opens_the_run(self):
        talk = run("prep-2", preparing=True, your_turn=True)
        lines = backlog(self.snapshot, {}, lambda repo, key: False, WIDE, preparing={"r/2": talk})
        self.assertIn("held", joined(lines))
        self.assertIn(("r", "prep-2"), [ref for line in lines for _, ref in refs(line)])

    def test_a_work_item_being_prepared_waits_on_the_backlog_tab(self):
        talk = run("prep-2", preparing=True, your_turn=True)
        self.assertEqual([w.tab for w in waiting([talk], [], lambda r: False, [])], ["Backlog"])

    def test_shows_a_failed_source(self):
        snapshot = {"repos": {"r": {"polled_at": 1.0, "error": "gh failed", "items": []}}}
        self.assertEqual(backlog(snapshot, {}, lambda repo, key: False)[0].style, "red")

    def test_says_so_before_the_first_poll(self):
        self.assertIn("Press r", backlog({}, {}, lambda repo, key: False)[0].text)

    def test_each_row_can_be_selected_wide_or_narrow(self):
        for width in (WIDE, 60):
            found = {ref for line in backlog(self.snapshot, {}, lambda repo, key: False, width) for _, ref in refs(line)}
            self.assertEqual(found, {("#work-item", f"r/{n}") for n in "1234"})

    def test_a_filter_keeps_matching_rows(self):
        lines = joined(backlog(self.snapshot, {}, lambda repo, key: False, WIDE, keep="read"))
        self.assertIn("Ready", lines)
        self.assertNotIn("New one", lines)


class Screen:
    """Enough of a curses window to draw on."""

    def __init__(self, width=120):
        self.width, self.marked = width, []

    def getmaxyx(self):
        return 30, self.width

    def erase(self):
        pass

    def refresh(self):
        pass

    def addnstr(self, y, x, text, size, attr):
        pass

    def chgat(self, y, x, size, attr):
        self.marked.append((y, x, size))

class Reach(Screen):
    """Remembers the furthest column anything was drawn to."""

    reach = 0

    def addnstr(self, y, x, text, size, attr):
        self.reach = max(self.reach, x + min(columns(text), size))

class Keys(unittest.TestCase):
    DRAFT = "https://github.com/o/r/pull/9"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name))
        for key in ("1", "2"):
            self.store.save(run(key, pane=f"w{key}:p1"))
            self.store.event(run(key), "claimed", override=False, restart=False)
        self.tools = mock.Mock()
        engine = mock.Mock(store=self.store, tools=self.tools, **{"queue_place.return_value": 0, "reviewable.return_value": False, "review_ready.return_value": False, "delivered.return_value": False, "handover.return_value": "", "budget.return_value": None})
        engine.throttle.hold_new.return_value = ""
        engine.throttle.pace.return_value = {"5h": (10, 3600)}
        engine.choices = lambda found: Engine.choices(engine, found)
        engine.targets = lambda found: Engine.targets(engine, found)
        self.board = Board(engine, {"repos": {}}, lambda: 500.0)

    def delivering(self):
        return {row.owner.key for rows in self.board.standing().on("Delivery").values() for row in rows if row.owner}

    def tap(self, x, y, width):
        self.board.mouse(x, y, curses.BUTTON1_PRESSED, width)
        return self.board.mouse(x, y, curses.BUTTON1_RELEASED, width)

    def drag(self, start, end, width=119):
        self.board.mouse(*start, curses.BUTTON1_PRESSED, width)
        self.board.mouse(*end, curses.REPORT_MOUSE_POSITION, width)
        return self.board.mouse(*end, curses.BUTTON1_RELEASED, width)

    def drawn(self, width=120):
        self.board.draw(Screen(width), collections.defaultdict(int))

    def spot(self, wanted):
        return next((left, top) for top, left, _, action in self.board.regions if action == wanted)

    def test_a_budget_stop_shows_the_spend_not_the_finished_report(self):
        found = run("1", stands="wait", over_budget=True, reason="It has spent $23.10 of its $20.00 budget: plan $23.10.", pane="w1:p1")
        self.store.save(found)
        report = self.store.files(found) / f"{found.current['id']}.md"
        report.write_text("## Needs you\n\n- Something from the report\n", encoding="utf-8")
        self.board.engine.budget.return_value = (23.1, 20.0)
        self.board.reload()
        text = joined(self.board.detail((found.repo, found.key), 100))
        self.assertIn("It has spent $23.10 of its $20.00 budget", text)
        self.assertIn("$23.10 of $20.00 budget", text.replace("It has spent $23.10 of its $20.00 budget", ""))
        self.board.engine.budget_for.return_value = 20
        [card] = self.board.cards(found)
        self.assertEqual((card.question, card.context, card.options[0]), (found.reason, ("Why now: It waits for you at plan.", USUAL), ("Carry on, with another $20.00 (recommended): keeps the work, spends more", "override", "")))
        self.assertEqual(self.board.stop_report(found), ("", ""))

    def notified(self, key, at):
        self.store.save(run(key, stands="wait", reason="Ask: which?"))
        self.store.write(FOCUS, {"ref": ["r", key], "at": at})
        self.board.reload()

    def test_the_board_opens_on_what_the_notification_was_about(self):
        self.board.tab = BACKLOG
        self.notified("2", 1.0)
        self.assertEqual((self.board.tab, self.board.picked), (0, ("r", "2")))

    def test_it_opens_there_once(self):
        self.notified("2", 1.0)
        self.board.press(curses.KEY_UP)
        self.board.tab = BACKLOG
        self.store.event(run("1"), "claimed", override=False, restart=False)
        self.board.reload()
        self.assertEqual(self.board.tab, BACKLOG)

    def test_a_card_half_answered_stays_put(self):
        self.board.asking = Ask("r/1", "?", (), (), "", "")
        self.notified("2", 1.0)
        self.assertIsNone(self.board.picked)

    def test_enter_opens_the_selected_run_and_esc_goes_back(self):
        self.board.press(curses.KEY_DOWN)
        self.board.press(10)
        self.assertEqual(self.board.open, ("r", "2"))
        self.assertIn("Workflow", joined(self.board.lines(100)))
        self.board.press(27)
        self.assertIsNone(self.board.open)

    def test_q_backs_out_of_a_run_then_leaves(self):
        self.board.press(10)
        self.assertTrue(self.board.press(ord("q")))
        self.assertFalse(self.board.press(ord("q")))

    def test_it_opens_on_now_with_tabs_in_workflow_order(self):
        self.assertEqual(self.board.tab, 0)
        self.assertLess(self.board.header().text.index("Backlog"), self.board.header().text.index("Delivery"))
        self.assertLess(self.board.header().text.index("Delivery"), self.board.header().text.index("Review"))

    def test_w_draws_the_board_phone_wide_and_back(self):
        screen = Reach(200)
        self.board.draw(screen, collections.defaultdict(int))
        self.assertTrue(self.board.edge)
        self.board.press(ord("w"))
        screen.reach = 0
        self.board.draw(screen, collections.defaultdict(int))
        self.assertEqual(self.board.edge, 0)
        self.assertLessEqual(screen.reach, 56)
        self.assertIn("w wide", joined(self.board.note(56)))
        self.board.press(ord("w"))
        self.board.draw(screen, collections.defaultdict(int))
        self.assertTrue(self.board.edge)

    def test_a_narrow_status_line_folds_and_keeps_every_part(self):
        self.board.press(ord("w"))
        screen = Reach(200)
        self.board.draw(screen, collections.defaultdict(int))
        self.assertLessEqual(screen.reach, 56)
        bottom = [" ".join(text for _, text in self.board.painted[y]) for y in (28, 29)]
        self.assertIn("RAM", bottom[0])
        self.assertIn("not updated yet", bottom[1])

    def test_a_narrow_header_names_only_the_current_tab(self):
        self.assertIn("Backlog", self.board.header(120).text)
        narrow = self.board.header(40).text
        self.assertIn("Now", narrow)
        self.assertNotIn("Backlog", narrow)
        self.assertLessEqual(columns(narrow), 40)

    def test_the_keys_fold_onto_rows_that_fit(self):
        rows = self.board.note(30)
        self.assertGreater(len(rows), 1)
        self.assertTrue(all(columns(row.text) <= 30 for row in rows))
        keys = [span.text for row in rows for span in row.spans if span.text.strip()]
        self.assertEqual(keys, [span.text for span in self.board.footer(30).spans if span.text.strip()])

    def test_backlog_is_where_nothing_opens(self):
        self.board.press(ord("\t"))
        self.board.press(10)
        self.assertEqual((self.board.tab, self.board.open), (1, None))

    def test_shift_tab_goes_back_and_wraps_round(self):
        self.board.press(curses.KEY_BTAB)
        self.assertEqual(self.board.tab, 6)
        self.board.press(curses.KEY_BTAB)
        self.assertEqual(self.board.tab, 5)

    def test_a_pr_opens_and_g_finds_its_run(self):
        self.store.save(run("1", pane="w1:p1", pr="u"))
        self.store.write(SNAPSHOT, {"repos": {}, "prs": {"polled_at": 200.0, "error": "", "items": [pr()]}})
        self.board.reload()
        self.board.tab = DELIVERY
        self.board.press(ord("\t"))
        self.assertIn("updated 5m ago", self.board.status().text)
        self.board.press(10)
        self.assertEqual(self.board.open, ("#pr", "u"))
        self.assertIn("Reviews", joined(self.board.lines(100)))
        self.board.press(ord("g"))
        self.tools.focus.assert_called_once_with("w1:p1")

    def test_the_selection_follows_the_run_when_rows_reorder(self):
        self.board.press(curses.KEY_DOWN)
        self.store.save(run("1", "stop", pane="w1:p1"))
        self.board.seen = None
        self.board.reload()
        self.assertEqual(self.board.selected(self.board.lines(100)), ("r", "2"))

    def test_g_goes_to_the_run_and_reports_a_lost_workspace(self):
        self.board.press(ord("g"))
        self.tools.focus.assert_called_once_with("w1:p1")
        self.tools.focus.side_effect = ToolError("gone")
        self.board.press(ord("g"))
        self.assertIn("no workspace", self.board.footer().text)
        self.board.press(curses.ERR)
        self.assertIn("no workspace", self.board.footer().text)
        self.board.press(curses.KEY_DOWN)
        self.assertNotIn("no workspace", self.board.footer().text)

    def test_a_new_file_shows_on_the_next_reload_and_opening_makes_no_calls(self):
        self.assertIn("not updated yet", self.board.status().text)
        self.store.write(SNAPSHOT, {"repos": {"r": {"polled_at": 200.0, "error": "", "items": []}}})
        self.board.reload()
        self.assertIn("updated 5m ago", self.board.status().text)
        self.tools.assert_not_called()

    def test_every_tab_draws_from_files_and_the_ages_of_prs_and_backlogs_are_told_apart(self):
        self.store.write(SNAPSHOT, {"repos": {"r": {"polled_at": 9000.0 - 1200, "error": "", "items": []}, "s": {"polled_at": 9000.0, "error": "", "items": []}}, "prs": {"polled_at": 9000.0 - 300, "error": "", "items": [pr()]}})
        self.board.clock = lambda: 9000.0
        with mock.patch("workshop.shell.subprocess.run", side_effect=AssertionError("a call to a tool")), mock.patch("workshop.shell.subprocess.Popen", side_effect=AssertionError("a call to a tool")):
            self.board.reload()
            for tab in range(6):
                self.board.tab = tab
                self.board.lines(100)
                self.assertIn("backlogs updated 20m ago, PRs updated 5m ago", self.board.status().text)

    def test_what_a_step_was_told_stays_off_the_board(self):
        found = run("1", "stop")
        self.store.save(found)
        for name in ("build.md", "prompt-build.md", "ticket.json"):
            (self.store.files(found) / name).write_text("x", encoding="utf-8")
        self.assertEqual([Path(p).name for p in self.board.reports(found)], ["build.md"])

    def test_tabs_show_what_needs_attention(self):
        self.store.save(run("1", "stop"))
        self.board.seen = None
        self.board.reload()
        self.assertIn(" ▸ Delivery 1 ", self.board.header().text)

    def test_preparing_is_not_delivery(self):
        self.store.save(run("prep-2", preparing=True, your_turn=True))
        self.board.seen = None
        self.board.reload()
        self.assertEqual([key for key in self.delivering() if key.startswith('prep-')], [])

    def test_r_refreshes_once_at_a_time(self):
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.press(ord("r"))
            self.board.press(ord("r"))
            self.assertEqual(thread.call_count, 1)
            thread.call_args.kwargs["target"]()
        self.tools.workshop.assert_called_once_with("refresh")
        self.assertFalse(self.board.refreshing)

    def test_capital_l_opens_the_lead_chat(self):
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.press(ord("L"))
            thread.call_args.kwargs["target"]()
        self.tools.workshop.assert_called_once_with("lead")

    def press_u(self, behind=True, said="", failing=None):
        self.store.write("workshop-update.json", {"missing": ["Fix"] if behind else []})
        self.tools.workshop.return_value, self.tools.workshop.side_effect = said, failing
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.press(ord("u"))
            if thread.called:
                thread.call_args.kwargs["target"]()
        return thread.called

    def test_u_runs_the_update_only_when_the_bottom_line_says_behind(self):
        self.assertFalse(self.press_u(behind=False))
        self.tools.workshop.assert_not_called()
        self.assertTrue(self.press_u())
        self.tools.workshop.assert_called_once_with("update")

    def test_q_waits_while_an_update_runs(self):
        self.board.pending.append(("update",))
        self.assertTrue(self.board.press(ord("q")))
        self.assertIn("update is running", self.board.message)
        self.board.pending.clear()
        self.assertFalse(self.board.press(ord("q")))

    def test_the_footer_offers_u_only_when_behind(self):
        self.store.write("workshop-update.json", {"missing": ["Fix"]})
        self.assertIn("u update", self.board.footer().text)
        self.store.write("workshop-update.json", {"missing": []})
        self.assertNotIn("u update", self.board.footer().text)

    def test_an_update_tells_you_to_reopen_for_longer_than_a_message_lasts(self):
        self.press_u(said="Installed abc1234: Fix.")
        self.assertTrue(self.board.reopen)
        self.board.clock = lambda: 500.0 + MESSAGE_SECONDS * 10
        self.assertIn("reopen the board", self.board.status().text)

    def test_nothing_to_update_a_refusal_and_going_back_say_no_reopen(self):
        self.press_u(said="Nothing to update: at main.")
        self.press_u(failing=ToolError("Not updating: r/1 has an agent at work."))
        self.assertIn("Not updating", self.board.message)
        self.press_u(failing=ToolError("The doctor failed. Went back to abc1234 and installed it."))
        self.assertIn("Went back", self.board.message)
        self.assertFalse(self.board.reopen)

    def stopped(self, stands="stop", step=0):
        self.store.save(run("1", stands, step=step, reason="Stuck", pane="w1:p1"))
        self.board.seen = None
        self.board.reload()

    def later(self):
        """Past the second a card that opened by itself holds `enter`."""
        now = self.board.clock() + 1
        self.board.clock = lambda: now

    def type_in(self, text):
        for letter in text:
            self.board.press(ord(letter))

    def sent(self):
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.press(10)
            thread.call_args.kwargs["target"]()
        return self.tools.workshop.call_args.args

    def test_a_running_run_offers_no_actions(self):
        self.assertNotIn("drop", self.board.footer().text)
        self.board.press(ord("d"))
        self.assertIsNone(self.board.asking)

    def test_a_stopped_run_offers_answer_and_drop(self):
        self.stopped()
        footer = self.board.footer().text
        self.assertIn("a answer", footer)
        self.assertIn("d drop", footer)
        self.assertEqual(self.board.run_actions(self.board.runs[0]), {ord("a"): "a answer", ord("d"): "d drop"})

    def test_a_blank_answer_on_a_stop_runs_it_again(self):
        self.stopped()
        self.board.press(ord("a"))
        self.assertIn("› 1. Run it again", joined(self.board.note(80)))
        self.assertEqual(self.sent(), ("retry", "r/1"))

    def test_a_run_that_lists_prs_offers_to_approve_and_merge_them(self):
        self.stopped(stands="wait")
        (self.store.files(self.board.runs[0]) / "merges.md").write_text("https://github.com/o/r/pull/1\nhttps://github.com/o/r/pull/2\n", encoding="utf-8")
        (self.store.files(self.board.runs[0]) / "merge-heads.json").write_text('{"https://github.com/o/r/pull/1": "abc1234def"}', encoding="utf-8")
        self.board.press(ord("a"))
        self.assertEqual(self.board.asking.options[0][:2], ("Approve and merge the 2 PRs listed", "merge-listed"))
        self.assertIn("#1 at abc1234", self.board.asking.context)
        self.assertIn("#2 with no commit recorded, so it asks again", self.board.asking.context)
        self.assertEqual(self.sent(), ("merge-listed", "r/1"))

    def test_heads_that_changed_under_an_open_card_arent_merged(self):
        self.stopped(stands="wait")
        folder = self.store.files(self.board.runs[0])
        (folder / "merges.md").write_text("https://github.com/o/r/pull/1\n", encoding="utf-8")
        (folder / "merge-heads.json").write_text('{"https://github.com/o/r/pull/1": "abc1234def"}', encoding="utf-8")
        self.board.press(ord("a"))
        (folder / "merge-heads.json").write_text('{"https://github.com/o/r/pull/1": "def5678abc"}', encoding="utf-8")
        self.board.press(10)
        self.tools.workshop.assert_not_called()
        self.assertIn("changed since this card opened", self.board.message)

    def answered_with_lead(self, left):
        self.stopped(stands="wait")
        self.board.press(ord("a"))
        self.type_in("Use dev")
        with mock.patch("workshop.board.question", return_value="Stuck"), mock.patch("workshop.board.left", return_value=left):
            sent = self.sent()
        self.board.carry_on()
        self.later()
        return sent

    def test_an_answer_becomes_a_standing_decision_only_on_a_yes(self):
        self.answered_with_lead(True)
        self.assertEqual(self.board.asking.command, "keep")
        self.assertEqual(self.sent(), ("keep", "r/1", "Use dev"))

    def test_no_offer_to_keep_an_answer_the_lead_agent_never_saw(self):
        self.answered_with_lead(False)
        self.assertNotEqual(getattr(self.board.asking, "command", ""), "keep")

    def test_a_stop_offers_a_talk_and_it_leaves_the_card_for_later(self):
        self.stopped()
        self.board.press(ord("a"))
        self.assertIn("Talk it through", joined(self.board.note(80)))
        while self.board.asking.options[self.board.choice][1] != "talk":
            self.board.press(curses.KEY_DOWN)
        self.assertEqual(self.sent(), ("talk", "r/1"))
        self.assertIsNone(self.board.asking)
        self.assertEqual(self.board.follow, {})

    def test_a_talk_is_never_the_default(self):
        self.board.begin_note(Ask("r/1", "Which API?", (), (("Talk it through with Claude first", "talk", ""),), "Answer", "answer"))
        self.assertEqual(self.board.choice, 1)

    def test_the_status_line_says_which_repo_the_pile_is_in(self):
        self.store.save(run("3", "stop"))
        self.store.save(Run(repo="q", key="9", repo_path="/", base="main", pipeline=PIPELINE, stands="stop"))
        self.board.seen = None
        self.board.reload()
        self.board.tab = 0
        chips = [span for line in self.board.listing(WIDE)[:1] for span in line.spans if span.action]
        self.assertEqual(sorted(span.text.split()[0] for span in chips), ["q", "r"])
        self.board.click_action(chips[0].action)
        self.assertEqual(self.board.filter, chips[0].text.split()[0])
        self.assertNotIn("waiting:", self.board.status().text)

    def test_words_on_a_stop_steer_the_next_try(self):
        self.stopped()
        self.board.press(ord("a"))
        self.type_in("use q and r")
        self.assertEqual(self.sent(), ("retry", "r/1", "use q and r"))

    def noted(self, text, width=40):
        self.stopped()
        self.board.press(ord("a"))
        self.type_in(text)
        return texts(self.board.note(width))

    def test_a_long_note_wraps_and_stays_in_view(self):
        shown = self.noted("word " * 30)
        self.assertGreater(len(shown), 3)
        self.assertTrue(all(columns(line) <= 40 for line in shown))
        self.assertIn("▌", "".join(shown))

    def test_a_very_long_note_stops_growing_and_follows_the_cursor(self):
        shown = self.noted("word " * 200)
        self.assertLessEqual(len(shown), NOTE_ROWS + 16)
        self.assertIn("▌", "".join(shown))
        for _ in range(900):
            self.board.press(curses.KEY_LEFT)
        self.assertIn("▌", joined(self.board.note(40)))

    def test_a_note_keeps_the_report_in_view(self):
        self.noted("short")
        self.assertLess(len(self.board.note(100)), NOTE_ROWS + 7)

    def test_the_cursor_moves_and_typing_goes_there(self):
        self.noted("helo")
        self.board.press(curses.KEY_LEFT)
        self.type_in("l")
        self.assertEqual(self.board.typed, "hello")
        self.board.press(curses.KEY_HOME)
        self.type_in("o")
        self.board.press(curses.KEY_END)
        self.type_in("!")
        self.assertEqual(self.board.typed, "ohello!")

    def test_delete_takes_the_next_letter(self):
        self.noted("abc")
        self.board.press(curses.KEY_HOME)
        self.board.press(curses.KEY_DC)
        self.assertEqual(self.board.typed, "bc")

    def test_backspace_works_mid_note(self):
        self.noted("abc")
        self.board.press(curses.KEY_LEFT)
        self.board.press(127)
        self.assertEqual(self.board.typed, "ac")

    def test_ctrl_w_takes_a_word_and_ctrl_u_the_rest(self):
        self.noted("one two three")
        self.board.press(23)
        self.assertEqual(self.board.typed, "one two ")
        self.board.press(21)
        self.assertEqual(self.board.typed, "")

    def test_esc_keeps_a_draft_for_that_key_and_run(self):
        self.noted("half a thought")
        self.board.press(27)
        self.board.press(ord("a"))
        self.assertEqual(self.board.typed, "half a thought")
        self.type_in(" done")
        self.board.press(27)
        self.board.press(ord("d"))
        self.assertEqual(self.board.typed, "")

    def test_sending_clears_the_draft(self):
        self.noted("words")
        self.assertEqual(self.sent(), ("retry", "r/1", "words"))
        self.board.press(ord("a"))
        self.assertEqual(self.board.typed, "")

    def test_a_paste_goes_in_whole_even_with_line_breaks(self):
        self.noted("start ")
        self.board.paste(Pasted(b"[200~one\r\ntwo\xc2\xa3\033[201~"))
        self.assertEqual(self.board.typed, "start one\ntwo£")
        self.assertIsNotNone(self.board.asking)

    def test_a_pasted_note_shows_its_lines(self):
        self.noted("")
        self.board.paste(Pasted(b"[200~one\ntwo\033[201~"))
        self.assertIn("   one", texts(self.board.note(80)))

    def test_a_plain_escape_is_still_an_escape(self):
        self.noted("x")
        with mock.patch("workshop.board.curses.ungetch"):
            self.assertEqual(self.board.paste(Pasted(b"")), 27)

    def test_keys_after_an_escape_arent_lost(self):
        self.noted("x")
        with mock.patch("workshop.board.curses.ungetch") as back:
            self.assertEqual(self.board.paste(Pasted(b"ab")), 27)
        self.assertEqual([c.args[0] for c in back.call_args_list], [ord("b"), ord("a")])

    def test_a_failure_stays_until_a_key_and_shows_in_full(self):
        self.tools.workshop.side_effect = ToolError("word " * 40)
        self.stopped()
        self.board.press(ord("d"))
        self.sent()
        self.board.clock = lambda: 5000.0
        self.assertGreater(len(self.board.note(40)), 3)
        self.assertEqual(joined(self.board.note(40)).count("word"), 40)
        self.board.press(ord("j"))
        self.assertNotIn("word", joined(self.board.note(40)))

    def test_typing_takes_backspace_and_esc_cancels(self):
        self.stopped()
        self.board.press(ord("a"))
        self.type_in("ab")
        self.board.press(127)
        self.assertEqual(self.board.typed, "a")
        self.board.press(27)
        self.assertIsNone(self.board.asking)
        self.tools.workshop.assert_not_called()

    def test_enter_during_another_command_queues_your_words_behind_it(self):
        self.stopped()
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.press(ord("r"))
            self.board.press(ord("a"))
            self.type_in("keep me")
            self.board.press(10)
            self.assertIsNone(self.board.asking)
            self.assertIn("1 queued", "".join(span.text for span in self.board.footer().spans))
            thread.call_args.kwargs["target"]()
        self.assertEqual(self.tools.workshop.call_args_list[:2], [mock.call("refresh"), mock.call("retry", "r/1", "keep me")])
        self.assertFalse(self.board.refreshing)

    def reported(self):
        self.board.press(10)
        path = self.store.files(run("1")) / "plan.md"
        path.write_text("Line one\n\nLine two\n", encoding="utf-8")
        return str(path)

    def test_a_report_opens_and_esc_returns_to_the_run(self):
        path = self.reported()
        self.assertIn("plan.md", joined(self.board.lines(100)))
        self.board.press(10)
        self.assertEqual(self.board.viewing, path)
        self.assertIn("Line two", joined(self.board.lines(100)))
        self.board.press(27)
        self.assertEqual((self.board.viewing, self.board.open), ("", ("r", "1")))

    def test_clicking_a_report_opens_it(self):
        path = self.reported()
        self.drawn()
        x, y = self.spot(("#file", path))
        self.tap(x + 3, y, 119)
        self.assertEqual(self.board.viewing, path)

    def test_the_status_follows_the_title_and_pr(self):
        lines = texts(drill(run(stands="finished", opened=True, pr="http://p/1"), [], "T", "", "/f", 90, handover="- New flag\nRecommendation: approve"))
        self.assertTrue(lines[1].startswith("PR:"))
        self.assertIn("waiting", lines[2])
        self.assertLess(2, next(i for i, t in enumerate(lines) if "Recommendation" in t))

    def draft(self):
        self.board.engine.reviewable.return_value = self.board.engine.review_ready.return_value = True
        self.store.save(run("7", stands="finished", pr="http://p/7", pane="w1:p1"))
        self.board.picked = ("r", "7")
        self.board.seen = None
        self.board.reload()

    def test_a_draft_only_offers_the_review(self):
        self.draft()
        self.assertIn("g review", self.board.footer().text)
        self.assertNotIn("ready", self.board.footer().text)
        self.board.press(ord("m"))
        self.assertIsNone(self.board.asking)

    def test_g_on_a_draft_goes_there_then_reopens_the_review(self):
        self.draft()
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.press(ord("g"))
            self.tools.focus.assert_called_once_with("w1:p1")
            thread.call_args.kwargs["target"]()
        self.tools.workshop.assert_called_once_with("review", "r/7")

    def on_pr(self, **fields):
        self.store.write(SNAPSHOT, {"repos": {}, "prs": {"polled_at": 200.0, "error": "", "items": [pr(**fields)]}})
        self.board.seen = None
        self.board.reload()
        self.board.tab = REVIEW
        self.board.picked = ("#pr", self.board.snapshot["prs"]["items"][0]["url"])

    def test_a_key_starts_an_ai_review_of_the_selected_pr(self):
        self.on_pr()
        self.assertIn("a ai review", self.board.footer().text)
        url = self.board.picked[1]
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.press(ord("a"))
            thread.call_args.kwargs["target"]()
        self.tools.workshop.assert_called_once_with("pr", url)

    def test_a_pr_with_a_run_or_merged_offers_no_ai_review(self):
        self.on_pr(move="done")
        self.assertNotIn("a ai review", self.board.footer().text)
        self.on_pr()
        self.store.save(run("pr-7", pr=self.board.picked[1]))
        self.board.seen = None
        self.board.reload()
        self.assertNotIn("a ai review", self.board.footer().text)
        self.board.press(ord("a"))
        self.tools.workshop.assert_not_called()

    def test_a_capital_key_uses_the_other_mode_and_m_claims(self):
        self.on_pr()
        url = self.board.picked[1]
        self.assertIn("A ai review, claimed", self.board.footer().text)
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.press(ord("A"))
            thread.call_args.kwargs["target"]()
        self.tools.workshop.assert_called_once_with("pr", url, "--claimed")
        self.tools.workshop.reset_mock()
        self.store.save(run("pr-7", stands="finished", pr=url, reviewing=True))
        self.board.seen = None
        self.board.reload()
        self.assertIn("m claim", self.board.footer().text)
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.press(ord("m"))
            thread.call_args.kwargs["target"]()
        self.tools.workshop.assert_called_once_with("claim", "r/pr-7")

    def test_a_review_shows_on_review_and_not_on_delivery(self):
        self.on_pr()
        self.store.save(run("pr-7", stands="working", pr=self.board.picked[1], reviewing=True))
        self.board.seen = None
        self.board.reload()
        self.assertIn("working", joined(self.board.listing(WIDE)))
        self.board.tab = DELIVERY
        self.assertNotIn("pr-7", joined(self.board.listing(WIDE)))

    def test_the_detail_gives_the_recommendation(self):
        self.on_pr()
        self.store.save(run("pr-7", stands="finished", pr=self.board.picked[1], reviewing=True))
        self.board.engine.handover.return_value = "Intent: x\nRecommendation: approve. It only adds a file."
        self.board.seen = None
        self.board.reload()
        self.assertEqual(self.board.advice(self.board.run_of(self.board.picked)), "AI: approve")
        self.assertIn(" check ", joined(self.board.detail(self.board.picked, WIDE)))

    def test_a_delivered_draft_is_drafted_until_you_let_it_go(self):
        draft = run("5", "finished", pr="u")
        self.assertEqual(draft.label, "drafted")
        self.assertIn("Needs you", joined(deliveries([draft], [], lambda r: "", WIDE)))
        draft.opened = True
        self.assertEqual(draft.label, "in review")

    def test_a_talk_waiting_for_you_needs_you(self):
        talking = run("prep-5", "working", your_turn=True, preparing=True)
        text = joined(deliveries([talking], [], lambda r: "", WIDE))
        self.assertIn("Needs you 1", text)
        self.assertNotIn("With agents", text)

    def test_a_merge_moves_a_work_item_to_operate(self):
        self.store.save(run("8", stands="finished", pr="u", deployed="preprod"))
        self.store.save(run("9", stands="finished", pr="v", landed="merged"))
        self.store.save(run("sweep-docs-1", stands="wait", sweeping="docs"))
        self.store.save(run("3", stands="wait"))
        self.board.seen = None
        self.board.reload()
        self.assertEqual({"3", "8", "9", "sweep-docs-1"} & self.delivering(), {"3"})
        self.board.tab = OPERATE
        text = joined(self.board.listing(WIDE))
        self.assertIn("r/8", text)
        self.assertIn("r/sweep-docs-1", text)
        self.assertEqual(len(self.board.piles()[OPERATE]), 1)

    def test_a_delivered_draft_stays_on_delivery_until_you_let_it_go(self):
        self.on_pr()
        self.store.save(run("9", stands="finished", pr=self.board.picked[1]))
        self.board.engine.reviewable.return_value = True
        self.board.seen = None
        self.board.reload()
        self.assertEqual(self.board.pr_items(), [])

    def test_drafts_arent_in_review_unless_a_run_is_on_one(self):
        self.on_pr(state="draft")
        self.assertEqual(self.board.pr_items(), [])
        self.store.save(run("pr-7", stands="working", pr=self.board.picked[1], reviewing=True))
        self.board.seen = None
        self.board.reload()
        self.assertEqual(len(self.board.pr_items()), 1)

    def test_a_draft_you_opened_yourself_is_in_review(self):
        self.on_pr(state="draft", mine=True)
        self.assertEqual(len(self.board.pr_items()), 1)
        self.assertIn("draft", joined(self.board.listing(WIDE)))

    def test_o_passes_on_the_selected_prs_link(self):
        self.on_pr()
        self.board.engine.tools.open_link.return_value = "Link copied"
        self.assertIn("o link", self.board.footer().text)
        self.board.press(ord("o"))
        self.board.engine.tools.open_link.assert_called_once_with(self.board.picked[1])
        self.assertEqual(self.board.message, "Link copied")

    def test_a_link_that_wont_open_says_why(self):
        self.on_pr()
        self.board.engine.tools.open_link.side_effect = ToolError("no browser")
        self.board.press(ord("o"))
        self.assertEqual(self.board.message, "no browser")

    def test_a_row_without_a_pr_has_no_link(self):
        self.store.save(run("7"))
        self.board.seen = None
        self.board.reload()
        self.board.tab = DELIVERY
        self.assertNotIn("o link", self.board.footer().text)

    def test_now_lists_runs_and_prs_in_one_order_and_each_once(self):
        self.store.save(run("3", "stop", pr="u"))
        self.store.save(run("4", "wait"))
        self.store.save(run("5", "finished", pr="z"))
        self.store.write(SNAPSHOT, {"repos": {}, "prs": {"polled_at": 200.0, "error": "", "items": [pr("u"), pr("v"), pr("w", mine=True, state="approved")]}})
        self.board.seen = None
        self.board.reload()
        self.board.tab = 0
        rows = self.board.choices(self.board.listing(WIDE))
        self.assertEqual(rows.count(("#pr", "u")), 1)
        self.assertEqual(rows[0], ("#pr", "u"))
        self.assertLess(rows.index(("r", "4")), rows.index(("r", "5")))
        self.assertLess(rows.index(("r", "5")), rows.index(("#pr", "w")))
        self.assertLess(rows.index(("#pr", "w")), rows.index(("#pr", "v")))

    def test_now_rows_say_which_tab_they_belong_to(self):
        self.store.save(run("4", "wait"))
        self.store.save(run("6", "wait", sweeping="docs"))
        self.store.write(SNAPSHOT, {"repos": {}, "prs": {"polled_at": 200.0, "error": "", "items": [pr("u")]}})
        self.board.seen = None
        self.board.reload()
        self.board.tab = 0
        kinds = {line.ref: line.text.split()[1] for line in self.board.listing(WIDE) if line.ref}  # after its number
        self.assertEqual([kinds[ref] for ref in (("r", "4"), ("r", "6"), ("#pr", "u"))], ["▸", "⟳", "⌕"])

    def test_now_with_nothing_says_so(self):
        self.board.tab = 0
        self.assertIn("Nothing needs you", joined(self.board.listing(WIDE)))

    def test_your_own_pr_has_no_ai_review(self):
        for state in ("approved", "checks failing", "awaiting review"):
            self.on_pr(mine=True, state=state)
            self.assertNotIn("ai review", self.board.footer().text)

    def test_dealing_with_a_row_selects_the_next(self):
        self.store.write(SNAPSHOT, {"repos": {}, "prs": {"polled_at": 1.0, "error": "", "items": [pr("a"), pr("b")]}})
        self.board.seen = None
        self.board.reload()
        self.board.tab, self.board.picked = REVIEW, ("#pr", "b")
        self.store.write(SNAPSHOT, {"repos": {}, "prs": {"polled_at": 2.0, "error": "", "items": [pr("a"), pr("b", "others", state="waiting for fixes")]}})
        self.board.seen = None
        self.board.reload()
        self.assertEqual(self.board.selected(self.board.listing(WIDE)), ("#pr", "a"))

    def test_a_row_that_didnt_need_you_keeps_its_selection(self):
        items = [pr("a"), pr("b", "others")]
        self.store.write(SNAPSHOT, {"repos": {}, "prs": {"polled_at": 1.0, "error": "", "items": items}})
        self.board.seen = None
        self.board.reload()
        self.board.tab, self.board.picked = REVIEW, ("#pr", "b")
        self.store.write(SNAPSHOT, {"repos": {}, "prs": {"polled_at": 2.0, "error": "", "items": items}})
        self.board.seen = None
        self.board.reload()
        self.assertEqual(self.board.picked, ("#pr", "b"))

    def test_a_used_up_limit_backs_off(self):
        self.board.snapshot = {"prs": {"error": "API rate limit already exceeded"}}
        self.board.caught = 400.0
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.catch_up()
        thread.assert_not_called()

    def test_an_action_refreshes_once_and_quietly(self):
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.catch_up()
            thread.return_value.start.assert_called_once()
            thread.call_args.kwargs["target"]()
        self.tools.workshop.assert_called_once_with("refresh")
        self.assertFalse(self.board.refreshing)

    def test_a_paste_with_no_box_open_goes_nowhere(self):
        self.assertEqual(self.board.paste(Pasted(b"[200~one\033[201~")), curses.ERR)

    def test_a_claimed_review_offers_no_claim(self):
        self.on_pr()
        self.store.save(run("pr-7", stands="finished", pr=self.board.picked[1], reviewing=True, claimed=True))
        self.board.seen = None
        self.board.reload()
        self.assertNotIn("m claim", self.board.footer().text)

    def test_a_fixed_pr_offers_asking_for_re_review_and_nothing_else(self):
        self.on_pr(mine=True, state="re-review")
        footer = self.board.footer().text
        self.assertIn("a re-review", footer)
        self.assertNotIn("ai re", footer)
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.press(ord("a"))
            thread.call_args.kwargs["target"]()
        self.assertEqual(self.tools.workshop.call_args_list[0].args, ("rerequest", self.board.picked[1]))

    def test_your_pr_that_lost_an_approval_offers_asking_again_and_says_why(self):
        self.store.write(APPROVALS, {"u": {"repo": "r", "key": "7", "had": [], "at": 0.0, "lost": ["ana"]}})
        self.on_pr(mine=True, move="others", state="awaiting review")
        self.assertIn("a re-review", self.board.footer().text)
        self.assertIn("A push took away ana's approval.", joined(self.board.pull_context(self.board.pr_items()[0], WIDE)))
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.press(ord("a"))
            thread.call_args.kwargs["target"]()
        self.assertEqual(self.tools.workshop.call_args_list[0].args, ("rerequest", "u"))

    def test_an_approval_given_again_or_failing_ci_leaves_asking_again_off(self):
        self.store.write(APPROVALS, {"u": {"repo": "r", "key": "7", "had": [], "at": 0.0, "lost": ["ana"]}})
        for fields in ({"reviews": {"ana": "APPROVED"}}, {"checks": "FAILURE"}):
            with self.subTest(**fields):
                self.on_pr(mine=True, move="others", state="awaiting review", **fields)
                self.assertNotIn("a re-review", self.board.footer().text)

    def test_comments_on_your_pr_offer_an_ai_reply(self):
        self.on_pr(mine=True, state="comments to address")
        self.assertIn("a ai reply", self.board.footer().text)
        self.assertNotIn("a ai review", self.board.footer().text)
        url = self.board.picked[1]
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.press(ord("a"))
            thread.call_args.kwargs["target"]()
        self.tools.workshop.assert_called_once_with("reply", url)

    def test_failing_ci_on_your_pr_offers_a_fix_before_a_reply(self):
        self.on_pr(mine=True, state="checks failing", checks="FAILURE", threads=2)
        self.assertIn("a fix CI", self.board.footer().text)
        url = self.board.picked[1]
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.press(ord("a"))
            thread.call_args.kwargs["target"]()
        self.tools.workshop.assert_called_once_with("fix-ci", url)

    def test_your_approved_pr_merges_after_you_confirm(self):
        self.on_pr(mine=True, state="approved")
        self.assertIn("M merge", self.board.footer().text)
        url = self.board.picked[1]
        self.board.press(ord("M"))
        self.assertEqual(self.board.asking.question, "Merge #u at abc1234?")
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.press(10)
            thread.call_args.kwargs["target"]()
        self.tools.workshop.assert_called_once_with("merge", url, "abc1234def")

    def test_a_row_with_no_head_offers_no_merge(self):
        self.on_pr(mine=True, state="approved", head="")
        self.assertNotIn("M merge", self.board.footer().text)

    def refused(self):
        """Presses enter on the open card, and the merge finds the PR has moved."""
        self.tools.workshop.side_effect = lambda *args: (_ for _ in ()).throw(ToolError("workshop merge failed: workshop: #9 changed since you approved it: it's at def5678abc now, not abc1234.")) if args[0] == "merge" else None
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.press(10)
            thread.call_args_list[0].kwargs["target"]()
        self.board.carry_on()
        self.later()

    def test_a_refused_merge_asks_again_once_at_the_new_head(self):
        self.on_pr(mine=True, state="approved")
        url = self.board.picked[1]
        self.board.press(ord("M"))
        self.refused()
        self.assertEqual(self.board.asking.question, "#u changed since you approved it. Merge it at def5678?")
        self.assertEqual(self.board.asking.options[0][1:], ("merge", "def5678abc"))
        self.refused()
        self.assertEqual(self.tools.workshop.call_args.args, ("merge", url, "def5678abc"))
        self.assertIsNone(self.board.asking)
        self.assertIn("changed since you approved it", self.board.message)
        self.board.press(ord("M"))  # a new go, so it can ask again
        self.refused()
        self.assertIsNotNone(self.board.asking)

    def test_a_refused_merge_opens_nothing_over_another_card(self):
        self.on_pr(mine=True, state="approved")
        self.board.press(ord("M"))
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.press(10)
        self.tools.workshop.side_effect = ToolError("workshop merge failed: workshop: #9 changed since you approved it: it's at def5678abc now, not abc1234.")
        other = self.board.merge_ask("https://github.com/o/r/pull/2", "0000000")
        self.board.begin_note(other)
        with mock.patch("workshop.board.threading.Thread"):
            thread.call_args.kwargs["target"]()
        self.board.carry_on()
        self.assertIs(self.board.asking, other)
        self.assertIsNone(self.board.moved)

    def test_a_draft_or_someone_elses_pr_offers_no_merge(self):
        for fields in ({"mine": True, "state": "draft"}, {"mine": False, "state": "approved"}):
            self.on_pr(**fields)
            self.assertNotIn("M merge", self.board.footer().text)

    def delivered_draft(self, **fields):
        self.on_pr(url=self.DRAFT, mine=True, state="draft", **fields)
        self.store.save(run("9", stands="finished", pr=self.DRAFT))
        self.board.engine.delivered.side_effect = lambda found: found.stands == "finished"
        self.board.seen = None
        self.board.reload()

    def test_your_finished_draft_merges_after_a_question_that_names_the_draft_step(self):
        self.delivered_draft()
        for tab in (NOW, DELIVERY):
            self.board.tab, self.board.picked = tab, ("r", "9")
            self.assertEqual(self.board.selected(self.board.lines(120)), ("r", "9"))
            self.assertIn("M merge", self.board.footer().text)
        self.board.press(ord("M"))
        self.assertEqual(self.board.asking.question, "Merge #9 at abc1234? It leaves draft first.")
        self.later()
        self.assertEqual(self.sent(), ("merge", self.DRAFT, "abc1234def"))

    def test_a_draft_that_moved_is_asked_about_again_with_the_draft_step(self):
        self.delivered_draft()
        self.board.picked, self.board.tab = ("r", "9"), DELIVERY
        self.board.press(ord("M"))
        self.refused()
        self.assertEqual(self.board.asking.question, "#9 changed since you approved it. Merge it at def5678? It leaves draft first.")

    def test_a_finished_fix_on_a_draft_leaves_the_delivery_to_say_if_it_merges(self):
        self.delivered_draft()
        self.store.save(run("ci-9", stands="finished", pr=self.DRAFT, fixing=True))
        self.board.seen = None
        self.board.reload()
        self.board.tab, self.board.picked = DELIVERY, self.board.standing().on("Delivery")["Needs you"][0].ref
        self.assertIn("M merge", self.board.footer().text)
        self.store.save(run("9", stands="working", pr=self.DRAFT))
        self.board.seen = None
        self.board.reload()
        self.board.picked = self.board.standing().on("Delivery")["Needs you"][0].ref
        self.told("#9 stays a draft until r/9 has finished.")

    def told(self, *words):
        self.board.press(ord("M"))
        self.assertIsNone(self.board.asking)
        for word in words:
            self.assertIn(word, self.board.footer().text)

    def test_m_on_a_red_merge_says_it_is_merged(self):
        self.store.write(BASES, {self.DRAFT: {"repo": "r", "slug": "o/r", "branch": "main", "at": 1.0, "red": ["ci"], "red_at": 1.0, "commit": "abc"}})
        self.board.seen = None
        self.board.reload()
        self.board.tab, self.board.picked = OPERATE, ("#pr", self.DRAFT)
        self.assertEqual(self.board.selected(self.board.lines(120)), ("#pr", self.DRAFT))
        self.told("#9 is already merged.")

    def test_m_on_a_row_without_a_pr_says_so(self):
        self.board.tab, self.board.picked = DELIVERY, ("r", "1")
        self.told("This row has no PR to merge.")

    def test_m_on_a_pr_it_cant_merge_says_why(self):
        for fields, why in (
            ({"mine": False, "state": "approved"}, "#9 is someone else's PR."),
            ({"mine": True, "state": "merged", "move": "done"}, "#9 is already merged."),
            ({"mine": True, "state": "closed", "move": "done"}, "#9 is closed."),
            ({"mine": True, "state": "approved", "head": ""}, "The board hasn't read #9 yet. Press r."),
            ({"mine": True, "state": "draft"}, f"No run delivered draft #9. Merge it with: workshop merge {self.DRAFT}"),
        ):
            with self.subTest(why):
                self.on_pr(url=self.DRAFT, **fields)
                self.board.shown, self.board.message = True, ""  # the last reason would hide the keys
                self.assertNotIn("M merge", self.board.footer().text)
                self.told(why)

    def test_m_on_a_draft_with_a_run_still_going_names_it(self):
        self.delivered_draft()
        for key, fields in (("9", {"stands": "working"}), ("ci-9", {"stands": "stop", "fixing": True})):
            with self.subTest(key):
                self.store.save(run("9", stands="finished", pr=self.DRAFT))
                self.store.save(run(key, pr=self.DRAFT, **fields))
                self.board.seen = None
                self.board.reload()
                self.board.tab, self.board.picked = DELIVERY, ("r", key)
                self.assertEqual(self.board.selected(self.board.lines(120)), ("r", key))
                self.told(f"#9 stays a draft until r/{key} has finished.")

    def test_m_on_a_run_whose_pr_the_board_hasnt_read_says_so(self):
        self.store.save(run("9", stands="finished", pr=self.DRAFT))
        self.board.seen = None
        self.board.reload()
        self.board.tab, self.board.picked = DELIVERY, ("r", "9")
        self.told("The board hasn't read #9 yet. Press r.")

    def test_m_on_a_landed_run_says_how_it_ended(self):
        for landed, why in (("merged", "#9 is already merged."), ("closed", "#9 is closed."), ("dropped", f"The run of #9 was dropped. Merge it with: workshop merge {self.DRAFT}")):
            with self.subTest(landed):
                self.store.save(run("9", stands="finished", pr=self.DRAFT, landed=landed))
                self.store.note("r", "9", "claimed", override=False, restart=False)
                self.board.seen = None
                self.board.reload()
                self.board.tab, self.board.shown, self.board.picked = OPERATE if landed == "merged" else DELIVERY, True, ("r", "9")
                self.assertEqual(self.board.selected(self.board.lines(120)), ("r", "9"))
                self.told(why)

    def test_m_on_a_draft_with_red_or_pending_checks_says_which(self):
        self.delivered_draft()
        for checks, which in (("FAILURE", "checks red"), ("ERROR", "checks red"), ("PENDING", "checks pending"), ("EXPECTED", "checks pending")):
            with self.subTest(checks):
                self.on_pr(url=self.DRAFT, mine=True, state="draft", checks=checks)
                self.board.tab, self.board.picked, self.board.message = DELIVERY, ("r", "9"), ""
                self.assertNotIn("M merge", self.board.footer().text)
                self.told(f"#9 stays a draft: {which}.")

    def test_the_merge_card_gives_the_work_item_and_its_title(self):
        self.delivered_draft()
        (self.store.files(self.store.load("r", "9")) / "work-item.md").write_text("# 9: Make it easy to find\n", encoding="utf-8")
        self.board.tab, self.board.picked = DELIVERY, ("r", "9")
        self.board.press(ord("M"))
        self.assertEqual(self.board.asking.context, ("r/9: Make it easy to find",))
        self.assertIn("r/9: Make it easy to find", "\n".join(row.text for row in self.board.note(120)))

    def test_the_merge_card_of_a_pr_no_run_made_gives_its_title(self):
        self.on_pr(mine=True, state="approved", title="Fix the typo")
        self.board.press(ord("M"))
        self.assertEqual(self.board.asking.context, ("Fix the typo",))

    def test_the_merge_card_says_what_the_second_check_holds_against_the_pr(self):
        self.delivered_draft()
        self.board.tab, self.board.picked = DELIVERY, ("r", "9")
        for record, said in (
            ({"verdict": "not safe"}, ("Note: its second check says not safe.",)),
            ({"verdict": "safe", "checking": "abc1234def"}, ("Note: its second check gave no verdict.",)),
            ({"verdict": "safe"}, ()),
        ):
            with self.subTest(record):
                self.store.write("second-checks.json", {"o/r#9": record})
                self.board.asking = None
                self.board.press(ord("M"))
                self.assertEqual(self.board.asking.context[1:], said)

    def test_the_merge_card_says_a_second_check_is_still_going(self):
        self.delivered_draft()
        self.store.save(run("check-9", check_of="9", start="abc1234def"))
        self.store.write("second-checks.json", {"o/r#9": {"checking": "abc1234def"}})
        self.board.seen = None
        self.board.reload()
        self.board.tab, self.board.picked = DELIVERY, ("r", "9")
        self.board.press(ord("M"))
        self.assertIn("Note: its second check hasn't ended.", self.board.asking.context)

    LONG = "https://github.com/artislismanis/herdr-workshop/pull/1112"
    SHA = "0123456789abcdef0123456789abcdef01234567"

    def test_a_command_to_copy_is_one_row_on_a_narrow_board(self):
        command = f"workshop merge {self.LONG} {self.SHA}"
        for said, row in ((f"Check it, then run {command}", command), (f"Check it, then run `{command}`, once.", f"`{command}`"), (f"Merge it with: workshop merge {self.LONG}", f"workshop merge {self.LONG}")):
            with self.subTest(said):
                self.assertIn(row, [line.text for line in boards.message_rows(said, 56)])

    def test_a_merge_after_command_is_one_row_too(self):
        said = "r/5 merges only after: the release Once that's true, clear it with workshop merge-after r/5."
        self.assertIn("workshop merge-after r/5", [line.text for line in boards.message_rows(said, 40)])

    def test_a_url_in_a_message_is_never_broken(self):
        self.assertIn(self.LONG, [line.text for line in boards.message_rows(f"{self.LONG} conflicts with main", 40)])

    def test_the_command_in_a_reason_stays_and_is_drawn_and_copied_whole(self):
        self.on_pr(url=self.LONG, mine=True, state="draft")
        self.board.press(ord("M"))
        command = f"workshop merge {self.LONG}"
        self.board.clock = lambda: 10**10  # long after a message goes
        self.board.phone = True
        for cols, spare in ((200, 0), (50, 1)):  # a phone's board on a wide screen, then a screen narrower than the command
            with self.subTest(cols=cols):
                screen = Screen(cols)
                screen.addnstr = mock.Mock()
                self.board.draw(screen, collections.defaultdict(int))
                drawn = [call.args for call in screen.addnstr.call_args_list]
                y, x, _, size, _ = next(args for args in drawn if args[2] == command)
                self.assertEqual((x, size), (0, len(command)))
                self.assertTrue(all(args[3] > 0 for args in drawn))  # curses fails on a size of 0
                self.assertEqual(min(args[0] for args in drawn if args[0] > y and args[2]) - y, 1 + spare)
                self.tools.copy.reset_mock()
                self.drag((0, y), (cols - 1, y))
                self.tools.copy.assert_called_once_with(command)

    def test_a_repo_set_to_admin_says_so_before_the_merge(self):
        self.on_pr(mine=True, state="review")
        self.board.cfg = {"repos": {self.board.picked[1].split("/pull/")[0].rsplit("/", 1)[-1]: {"merge": "admin"}}}
        self.board.press(ord("M"))
        self.assertIn("with admin override", self.board.asking.question)

    def test_a_fix_under_way_offers_no_second_one(self):
        self.on_pr(mine=True, state="checks failing", checks="FAILURE")
        self.store.save(run("ci-7", pr=self.board.picked[1], fixing=True))
        self.board.seen = None
        self.board.reload()
        self.assertNotIn("a fix CI", self.board.footer().text)

    def test_a_delivered_draft_with_failing_ci_offers_a_fix_from_delivery(self):
        self.on_pr(url="https://example.test/pr/9", mine=True, state="draft", checks="ERROR")
        self.store.save(run("9", stands="finished", pr="https://example.test/pr/9"))
        self.board.engine.delivered.return_value = True
        self.board.seen = None
        self.board.reload()
        self.board.tab, self.board.picked = DELIVERY, ("r", "9")
        self.assertIn("a fix CI", self.board.footer().text)

    def test_a_reply_under_way_offers_no_second_one(self):
        self.on_pr(mine=True, state="changes requested")
        self.store.save(run("reply-7", pr=self.board.picked[1], replying=True))
        self.board.seen = None
        self.board.reload()
        self.assertNotIn("a ai reply", self.board.footer().text)

    def test_new_commits_offer_another_ai_review(self):
        self.board.engine.review_ready.return_value = True
        self.on_pr(state="re-review")
        url = self.board.picked[1]
        self.store.save(run("pr-7", stands="finished", pr=url))
        self.board.seen = None
        self.board.reload()
        self.assertIn("a ai review", self.board.footer().text)
        self.on_pr(state="waiting for fixes")
        self.assertNotIn("a ai review", self.board.footer().text)

    def test_a_message_clears_by_itself(self):
        now = [500.0]
        self.board.clock = lambda: now[0]
        self.board.say("Hello")
        self.assertIn("Hello", self.board.footer().text)
        now[0] += 6
        self.assertIn("g workspace", self.board.footer().text)

    def test_a_failed_command_shows_why(self):
        self.tools.workshop.side_effect = ToolError("no such run")
        self.stopped()
        self.board.press(ord("d"))
        self.sent()
        self.assertIn("no such run", self.board.footer().text)

    def test_enter_on_a_sweep_runs_it_now_after_a_yes(self):
        self.board.cfg = {"repos": {"r": {"sweeps": {"docs": "manual"}}}}
        self.board.tab = OPERATE
        self.assertIn("enter run now", self.board.footer(WIDE).text)
        self.board.press(10, WIDE)
        self.assertIn("Run the docs sweep on r now?", joined(self.board.note(100)))
        self.assertEqual(self.sent(), ("sweep", "r", "docs"))

    def test_p_on_the_backlog_asks_which_work_item_to_prepare(self):
        self.board.tab = BACKLOG
        self.assertIn("p prepare", self.board.footer().text)
        self.board.press(ord("p"))
        self.assertIn("idea", joined(self.board.note(100)))
        self.type_in("7")
        self.assertEqual(self.sent(), ("size", "7"))

    def test_with_several_repos_p_asks_which_one_first(self):
        self.board.cfg = {"repos": {"one": {}, "two": {}}}
        self.board.tab = BACKLOG
        self.board.press(ord("p"))
        self.assertEqual([label for label, _, _ in self.board.asking.options], ["one", "two"])
        self.board.press(curses.KEY_DOWN)
        self.board.press(10)
        self.assertEqual(self.board.typed, "")
        self.assertIn("in two?", joined(self.board.note(100)))
        self.type_in("7")
        self.assertEqual(self.sent(), ("size", "two/7"))

    def test_q_queues_a_designed_row_at_once_and_no_other(self):
        self.on_backlog()
        for work_item, column in (("b/1", "new"), ("b/2", "designed"), ("b/3", "queued")):
            with self.subTest(column=column):
                self.board.picked = ("#work-item", work_item)
                with mock.patch.object(self.board, "send") as send:
                    self.assertEqual("Q queue" in self.board.footer(WIDE).text, column == "designed")
                    self.board.press(ord("Q"), WIDE)
                self.assertEqual([call.args for call in send.call_args_list], [("queue", "b/2"), ("refresh",)] if column == "designed" else [])
                self.assertIsNone(self.board.asking)

    def on_backlog(self):
        self.store.write(SNAPSHOT, {"repos": {"b": Backlog.snapshot["repos"]["r"]}})  # r has runs 1 and 2, so its work items would be started
        self.board.cfg = {"repos": {"b": {}}}
        self.board.seen = None
        self.board.reload()
        self.board.tab = BACKLOG

    def test_backlog_rows_go_up_and_down_across_sections_and_left_and_right_by_section(self):
        self.on_backlog()
        lines = self.board.lines(WIDE)
        self.assertEqual(self.board.choices(lines), [("#work-item", f"b/{n}") for n in "3421"])
        at = lambda: self.board.selected(self.board.lines(WIDE))[1]  # noqa: E731
        def walk(*keys):
            seen = []
            for key in keys:
                self.board.press(key, WIDE)
                seen.append(at())
            return seen

        down, up, left, right = curses.KEY_DOWN, curses.KEY_UP, curses.KEY_LEFT, curses.KEY_RIGHT
        self.assertEqual(walk(down, down, down, down), ["b/4", "b/2", "b/1", "b/1"])
        self.assertEqual(walk(up, up, up, up), ["b/2", "b/4", "b/3", "b/3"])
        self.assertEqual(walk(down, right, right, right), ["b/4", "b/2", "b/1", "b/1"])  # Planned is empty, so right goes on to New
        self.assertEqual(walk(left, left, down, left), ["b/2", "b/3", "b/4", "b/4"])
        self.assertEqual(walk(*map(ord, "jlhk")), ["b/2", "b/1", "b/2", "b/4"])

    def test_the_whole_backlog_row_takes_a_click(self):
        self.on_backlog()
        self.board.picked = ("#work-item", "b/2")
        self.board.draw(Screen(WIDE + 1), collections.defaultdict(int))
        y = next(y for y, spans in self.board.painted.items() if any("b/2" in text for _, text in spans))
        ends = [(left, right) for top, left, right, action in self.board.regions if top == y and action == ("#work-item", "b/2")]
        self.assertEqual((min(ends)[0], max(ends)[1]), (0, WIDE - 2))
        self.assertTrue(all(left == right for (_, right), (left, _) in zip(ends, ends[1:])))
        for x in (0, WIDE // 2, WIDE - 3):
            self.board.open = None
            self.board.click(x, y, WIDE + 1)
            self.assertEqual(self.board.open, ("#work-item", "b/2"))

    def test_o_opens_the_work_item_of_the_row(self):
        self.on_backlog()
        self.board.snapshot["repos"]["b"]["items"][2]["url"] = "https://x.test/3"
        with mock.patch.object(self.board, "open_link") as opened:
            self.board.press(ord("o"), WIDE)
        opened.assert_called_once_with("https://x.test/3")

    def test_enter_opens_a_row_and_p_prepares_it(self):
        self.on_backlog()
        self.board.press(curses.KEY_RIGHT, WIDE)
        self.board.press(10, WIDE)
        self.assertIn("Q queues it", joined(self.board.lines(WIDE)))
        self.board.press(ord("p"), WIDE)
        self.assertEqual(self.board.asking.options[0][0], "b/2  Ready")
        self.assertEqual(self.sent(), ("size", "b/2"))

    def test_a_new_work_item_says_p_asks_its_size_first(self):
        self.on_backlog()
        self.board.picked = ("#work-item", "b/1")
        self.board.press(10, WIDE)
        self.assertIn("p asks its size first", joined(self.board.lines(WIDE)))

    def asked_for_size(self, **entry):
        """You chose a work item to prepare, and the size command has finished."""
        self.board.tab = BACKLOG
        self.board.press(ord("p"))
        self.type_in("7")
        self.sent()
        self.board.refreshing = False  # the thread was stubbed, so nothing else clears it
        self.board.pending.clear()
        if entry:
            self.store.write(SIZING, {"7": {"ticket": "r/7", "size": "", "why": "", "label": False, "ask": True} | entry})

    def sizes(self):
        return [label.split()[0] for label, _, _ in self.board.asking.options]

    def test_the_size_is_asked_with_the_suggestion_first_and_why(self):
        self.asked_for_size(size="L", why="Several parts.")
        self.board.carry_on()
        self.later()
        self.assertEqual(self.sizes(), ["L", "S", "M"])
        self.assertIn("Suggested L: Several parts.", joined(self.board.note(100)))
        self.assertEqual(self.answered(), ("prepare", "r/7", "--large", "--low-risk"))

    def answered(self):
        """Takes the first size, then the first risk."""
        self.board.press(10)
        self.assertEqual(self.board.pending, [])  # nothing is prepared until the risk is chosen
        return self.sent()

    def test_the_risk_is_asked_after_the_size_with_the_suggestion_first(self):
        self.asked_for_size(size="S", risk="high", risk_why="Changes the login.", risk_label=False)
        self.board.carry_on()
        self.later()
        self.board.press(10)
        self.assertEqual((self.board.asking.question, self.sizes()), ("What's the risk?", ["high", "low", "medium"]))
        self.assertIn("Suggested high: Changes the login.", joined(self.board.note(100)))
        self.board.press(curses.KEY_DOWN)
        self.assertEqual(self.sent(), ("prepare", "r/7", "--small", "--low-risk"))

    def test_a_labelled_risk_is_first_and_says_so(self):
        self.asked_for_size(size="M", risk="medium", risk_label=True)
        self.board.carry_on()
        self.later()
        self.board.press(10)
        self.assertIn("It's labelled medium risk.", joined(self.board.note(100)))
        self.assertEqual(self.sent(), ("prepare", "r/7", "--medium", "--medium-risk"))

    def test_a_labelled_size_is_first_and_says_so(self):
        self.asked_for_size(size="S", label=True)
        self.board.carry_on()
        self.later()
        self.assertIn("It's labelled S.", joined(self.board.note(100)))
        self.assertEqual(self.answered(), ("prepare", "r/7", "--small", "--low-risk"))

    def test_with_no_suggestion_medium_is_first(self):
        self.asked_for_size(size="")
        self.board.carry_on()
        self.later()
        self.assertEqual(self.sizes(), ["M", "S", "L"])
        self.assertEqual(self.answered(), ("prepare", "r/7", "--medium", "--low-risk"))

    def test_the_size_question_takes_no_words_of_your_own(self):
        self.asked_for_size(size="")
        self.board.carry_on()
        self.later()
        self.type_in("huge")
        self.board.press(curses.KEY_DOWN)
        self.board.press(curses.KEY_DOWN)
        self.board.press(curses.KEY_DOWN)
        self.assertEqual(self.answered(), ("prepare", "r/7", "--large", "--low-risk"))

    def test_a_work_item_past_new_is_prepared_at_once(self):
        self.asked_for_size(ask=False)
        with mock.patch("workshop.board.threading.Thread"):
            self.board.carry_on()
        self.assertIsNone(self.board.asking)
        self.assertEqual(self.board.pending, [("prepare", "r/7")])

    def test_the_size_waits_for_the_command(self):
        self.asked_for_size(size="S")
        self.board.refreshing = True
        self.board.carry_on()
        self.assertIsNone(self.board.asking)
        self.board.refreshing = False
        self.board.carry_on()
        self.assertEqual(self.board.asking.key, "r/7")

    def test_the_size_never_replaces_a_question_youre_answering(self):
        self.asked_for_size(size="S")
        self.board.press(ord("p"))
        asking = self.board.asking
        self.board.carry_on()
        self.assertIs(self.board.asking, asking)
        self.board.press(27)
        self.board.carry_on()
        self.assertEqual(self.board.asking.key, "r/7")

    def test_a_size_command_that_failed_asks_nothing(self):
        self.asked_for_size(size="S")
        self.board.failed = True
        self.board.carry_on()
        self.assertEqual((self.board.asking, self.board.sizing), (None, []))

    def test_a_failed_size_command_stays_failed_past_the_next_command(self):
        self.board.tab = BACKLOG
        self.board.press(ord("p"))
        self.type_in("7")
        with mock.patch("workshop.board.threading.Thread"):
            self.board.press(10)
        self.store.write(SIZING, {"7": {"ticket": "r/7", "size": "S", "why": "", "label": False, "ask": True}})
        self.board.begin_note(Ask("r/1", "Run it again?", (), (("Yes", "retry", ""),), "", "retry"))

        def said(*args):
            if args[0] == "size":
                raise ToolError("size did not run")
            return ""

        self.tools.workshop.side_effect = said
        with mock.patch.object(self.board, "catch_up"), mock.patch("workshop.board.threading.Thread"):
            self.board.work_through()
            self.board.send("review", "r/1")
            self.board.work_through()
        self.board.press(27)
        self.board.carry_on()
        self.assertEqual((self.board.asking, self.board.sizing), (None, []))

    def test_with_nothing_saved_the_board_stops_waiting(self):
        self.asked_for_size()
        self.board.carry_on()
        self.assertEqual((self.board.asking, self.board.sizing), (None, []))

    def test_p_on_a_row_still_takes_an_idea(self):
        self.on_backlog()
        self.board.press(ord("p"), WIDE)
        self.type_in("a dark mode")
        self.assertEqual(self.sent(), ("size", "b/a dark mode"))

    def test_a_filter_narrows_the_list_and_its_keys_are_only_typing(self):
        self.board.tab = DELIVERY
        self.store.save(run("2", "stop", pane="w2:p1"))
        self.board.seen = None
        self.board.reload()
        self.board.press(ord("/"))
        for key in "r/1":
            self.board.press(ord(key))
        self.board.press(ord("d"))
        self.assertIsNone(self.board.asking)
        self.board.press(curses.KEY_BACKSPACE)
        self.board.press(10)
        self.assertEqual([line.run.key for line in self.board.lines(WIDE) if line.run], ["1"])
        self.assertIn("esc clear /r/1", self.board.footer().text)
        self.board.press(27)
        self.assertEqual(len([line for line in self.board.lines(WIDE) if line.run]), 2)

    def test_a_review_run_and_its_pr_wait_on_you_once(self):
        self.store.save(run("pr-7", "finished", pr="u", reviewing=True))
        self.store.write(SNAPSHOT, {"repos": {}, "prs": {"polled_at": 1.0, "error": "", "items": [pr()]}})
        self.board.seen = None
        self.board.reload()
        self.assertEqual([w.ref for w in self.board.waiting()], [("#pr", "u")])

    def test_a_tab_gets_a_dot_when_something_new_needs_you_there(self):
        new = lambda: [self.board.header().spans[n - 1].text.split()[1] for n, span in enumerate(self.board.header().spans) if span.style == "row-yellow"]  # noqa: E731
        self.assertEqual(new(), [])
        self.store.save(run("3", "stop"))
        self.board.seen = None
        self.board.reload()
        self.assertEqual(new(), ["Delivery"])
        self.assertIn("Delivery 1", self.board.header().text)
        self.board.tab = DELIVERY
        self.board.header()
        self.assertEqual(new(), [])

    def test_a_pr_opened_to_the_team_leaves_delivery_for_review(self):
        self.store.save(run("5", "finished", pr="u", opened=True))
        self.store.save(run("6", "finished", pr="d"))
        self.board.seen = None
        self.board.reload()
        self.assertEqual(self.delivering() & {"5", "6"}, {"6"})

    def test_no_prepare_key_away_from_the_backlog(self):
        self.board.tab = REVIEW
        self.assertNotIn("p prepare", self.board.footer().text)

    def test_your_turn_counts_as_waiting_on_you_and_can_be_dropped(self):
        self.store.save(Run(repo="r", key="prep-7", repo_path="/", base="main", pipeline=PIPELINE, preparing=True, your_turn=True))
        self.board.seen = None
        self.board.reload()
        self.board.tab = BACKLOG
        self.assertEqual((len(self.board.piles()[BACKLOG]), len(self.board.piles()[DELIVERY])), (1, 0))
        self.assertEqual(list(self.board.run_actions(self.board.runs[-1]).values()), ["d drop"])

    def at_gate(self):
        steps = [{"id": "tasks", "kind": "agent"}, {"id": "approve", "kind": "gate", "report": "tasks", "ask": "Are these the right tasks?", "go": "Start building"}]
        found = Run(repo="r", key="1", repo_path="/", base="main", pipeline={"name": "x", "steps": steps}, stands="wait", step=1, reason="Are these the right tasks?")
        self.store.save(found)
        (self.store.files(found) / "tasks.md").write_text("Add the flag in main.\n\nVERDICT: READY\n", encoding="utf-8")
        self.board.seen = None
        self.board.reload()
        self.board.tab = DELIVERY
        return found

    def test_a_change_at_a_gate_can_go_back_to_a_step_you_choose(self):
        steps = [{"id": "tasks", "kind": "agent"}, {"id": "build", "kind": "agent"}, {"id": "ci", "kind": "ci", "then": {"FAILED": {"goto": "build"}}}]
        self.store.save(Run(repo="r", key="1", repo_path="/", base="main", pipeline={"name": "x", "steps": steps}, stands="wait", step=2, reason="Push the fix?"))
        self.board.seen = None
        self.board.reload()
        self.board.tab = DELIVERY
        for moves, sent in (([], ("send-to", "r/1", "build", "Rethink it")), ([curses.KEY_DOWN], ("send-to", "r/1", "tasks", "Rethink it"))):
            self.board.press(ord("a"))
            self.type_in("Rethink it")
            self.board.press(10)
            self.assertEqual(self.board.asking.question, "Send it back to which step?")
            self.assertEqual([label for label, _, _ in self.board.asking.options], ["build, as usual", "tasks"])
            for key in moves:
                self.board.press(key)
            self.assertEqual(self.sent(), sent)
            self.board.pending.clear()

    def test_leaving_the_step_picker_keeps_your_words_on_the_gates_card(self):
        steps = [{"id": "tasks", "kind": "agent"}, {"id": "build", "kind": "agent"}, {"id": "ci", "kind": "ci", "then": {"FAILED": {"goto": "build"}}}]
        self.store.save(Run(repo="r", key="1", repo_path="/", base="main", pipeline={"name": "x", "steps": steps}, stands="wait", step=2, reason="Push the fix?"))
        self.board.seen = None
        self.board.reload()
        self.board.tab = DELIVERY
        self.board.press(ord("a"))
        self.type_in("Rethink it")
        self.board.press(10)
        self.board.press(27)
        self.assertIsNone(self.board.asking)
        self.board.press(ord("a"))
        self.assertEqual((self.board.asking.command, self.board.typed), ("send-to build", "Rethink it"))

    def test_a_gate_shows_what_youre_deciding(self):
        found = self.at_gate()
        text = joined(self.board.detail((found.repo, found.key), 100))
        self.assertIn("Are these the right tasks?", text)
        self.assertIn("Add the flag in main.", text)
        self.assertNotIn("VERDICT", text)

    def test_a_gate_says_what_the_work_is_for(self):
        found = self.at_gate()
        (self.store.files(found) / "work-item.md").write_text("# 1: A title\n\nPeople can't greet a team.\n", encoding="utf-8")
        lines = texts(self.board.detail((found.repo, found.key), 100))
        self.assertIn("right tasks", lines[0])
        lines = lines[next(i for i, t in enumerate(lines) if "Steps, log and cost" in t):]
        self.assertLess(next(i for i, t in enumerate(lines) if "can't greet" in t), next(i for i, t in enumerate(lines) if "right tasks" in t))

    def test_a_long_work_item_is_cut_and_says_where_the_rest_is(self):
        found = self.at_gate()
        (self.store.files(found) / "work-item.md").write_text("# 1: A title\n\n" + "line\n" * 30, encoding="utf-8")
        text = joined(self.board.detail((found.repo, found.key), 100))
        self.assertIn("more in work-item.md", text)
        self.assertLess(text.count("│ line"), 10)

    def test_a_sweep_has_no_work_item_to_show(self):
        found = self.at_gate()
        found.sweeping = "docs"
        self.store.save(found)
        (self.store.files(found) / "work-item.md").write_text("# k\n\nOpen tickets:\n- 1: One\n", encoding="utf-8")
        self.board.seen = None
        self.board.reload()
        self.assertNotIn("The work item", joined(self.board.detail((found.repo, found.key), 100)))

    def test_a_gates_report_shows_once(self):
        found = self.at_gate()
        self.assertEqual(joined(self.board.detail((found.repo, found.key), 100)).count("Add the flag in main."), 1)

    def test_the_question_and_its_context_live_with_the_answer(self):
        self.at_gate()
        self.board.press(ord("a"))
        card = texts(self.board.note(100))
        self.assertLess(next(i for i, t in enumerate(card) if "right tasks" in t), next(i for i, t in enumerate(card) if "Start building" in t))

    DECISION = "## Decision\n\nAsk: Build it this way?\nWhy now: People asked for a flag.\nWhy now: Nothing parses arguments yet.\nOption 1: Use argparse. Standard, but heavier.\nOption 2: Read argv by hand. Light, but fragile.\nRecommendation: 1, as it is standard.\n\n## Tasks\n\nLong version.\n"

    def test_the_card_is_the_brief_and_nothing_else(self):
        found = self.at_gate()
        (self.store.files(found) / "tasks.md").write_text(self.DECISION, encoding="utf-8")
        self.board.press(ord("a"))
        text = joined(self.board.note(100))
        self.assertEqual(self.board.asking.question, "Build it this way?")
        for line in ("Why now: People asked for a flag.", "Why now: Nothing parses arguments yet.", "Use argparse. Standard, but heavier.", "Read argv by hand."):
            self.assertIn(line, text)
        self.assertNotIn("Long version", text)

    def test_a_brief_line_that_runs_on_is_cut(self):
        found = self.at_gate()
        (self.store.files(found) / "tasks.md").write_text("## Decision\n\nAsk: Go?\nWhy now: " + "word " * 200 + "\n", encoding="utf-8")
        self.board.press(ord("a"))
        self.assertLess(joined(self.board.note(100)).count("word"), 45)

    def test_no_brief_means_no_wall_of_text(self):
        found = self.at_gate()
        (self.store.files(found) / "tasks.md").write_text("step\n" * 30, encoding="utf-8")
        self.board.press(ord("a"))
        text = joined(self.board.note(100))
        self.assertNotIn("step", text)
        self.assertIn("Are these the right tasks?", text)

    MANY = "## Decision\n\nOverview: Two calls before building\n\nAsk: Call it --whisper?\nWhy now: The name shows in help.\nOption 1: Call it --whisper. Short.\nRecommendation: 1, as it is short.\nAsk: Add -w?\nWhy now: A short form is common.\nOption 1: Add -w. Quick to type.\nRecommendation: 1, as it is quick.\n\n## Tasks\n\nLong.\n"

    def many(self):
        found = self.at_gate()
        (self.store.files(found) / "tasks.md").write_text(self.MANY, encoding="utf-8")
        self.board.press(ord("a"))
        return found

    def test_several_decisions_get_a_card_each_with_how_they_fit(self):
        self.many()
        self.assertEqual(self.board.asking.question, "1 of 2: Call it --whisper?")
        self.assertIn("Overview: Two calls before building", joined(self.board.note(100)))
        self.board.press(10)
        self.assertEqual(self.board.asking.question, "2 of 2: Add -w?")
        self.tools.workshop.assert_not_called()

    def test_agreeing_with_them_all_is_one_go(self):
        self.many()
        self.board.press(10)
        self.assertEqual(self.sent(), ("send-to", "r/1", "Call it --whisper? Call it --whisper. Short.\nAdd -w? Add -w. Quick to type."))

    def test_an_answer_says_which_repo_when_two_share_the_key(self):
        self.store.save(dataclasses.replace(run("1", "finished"), repo="another"))
        self.many()
        self.board.press(10)
        _, key, *_ = self.sent()
        self.assertEqual(self.store.find(key).repo, "r")

    def test_your_words_on_any_of_them_go_back_together(self):
        self.many()
        self.board.press(10)
        self.type_in("no short form")
        self.assertEqual(self.sent(), ("send-to", "r/1", "Call it --whisper? Call it --whisper. Short.\nAdd -w? no short form"))

    def test_esc_keeps_your_place_in_a_series(self):
        self.many()
        self.board.press(10)
        self.board.press(27)
        self.board.press(ord("a"))
        self.assertEqual(self.board.asking.question, "2 of 2: Add -w?")

    def asked(self, reason):
        self.store.save(Run(repo="r", key="1", repo_path="/", base="main", pipeline={"name": "x", "steps": [{"id": "plan", "kind": "agent"}]}, stands="wait", reason=reason))
        self.board.seen = None
        self.board.reload()
        self.board.press(ord("a"))

    CARD = "Ask: Which one?\nWhy now: Two APIs exist.\nWhy now: Only v2 is kept.\nOption 1: Use v1. Old, but it works.\nOption 2: Use v2. New, so it needs a port.\nRecommendation: 2, as v1 is going."

    def test_a_good_card_shows_its_parts_and_opens_on_the_recommendation(self):
        self.asked(f"plan asks: {self.CARD}")
        text = joined(self.board.note(100))
        for part in ("Why now: Two APIs exist.", "Why now: Only v2 is kept.", "Use v1. Old, but it works."):
            self.assertIn(part, text)
        self.assertLess(text.index("Use v2"), text.index("Use v1"))
        self.assertIn("› 2. Use v2. New, so it needs a port. (recommended)\n", text)
        self.assertIn("Recommendation: as v1 is going.", text)
        self.assertTrue(self.board.asking.recommended)
        self.assertEqual(self.sent(), ("answer", "r/1", "Use v2. New, so it needs a port."))

    def test_at_a_gate_the_agents_options_come_before_the_gates(self):
        found = self.at_gate()
        (self.store.files(found) / "tasks.md").write_text(f"## Decision\n\n{self.CARD}\n", encoding="utf-8")
        self.board.press(ord("a"))
        labels = [label for label, _, _ in self.board.asking.options]
        self.assertEqual([i for i, label in enumerate(labels) if "Start building" in label or "Use v" in label], [0, 1, 2])
        self.assertIn("Start building", labels[2])

    def test_a_card_that_breaks_a_limit_says_it_didnt_parse(self):
        for reason in ("plan asks: What: Two APIs\nAsk: Which one?", "plan asks: " + self.CARD.replace("Two APIs", "word " * 30)):
            self.asked(reason)
            self.assertIn("didn't parse", joined(self.board.note(100)))
            self.board.press(27)

    def test_a_plain_stop_has_no_note_about_a_card(self):
        self.asked("Which one?")
        self.assertNotIn("parse", joined(self.board.note(100)))

    def test_a_gate_with_a_broken_card_says_so_and_shows_the_report(self):
        found = self.at_gate()
        (self.store.files(found) / "tasks.md").write_text("## Decision\n\nWhat: A\nAsk: B?\n\nLong version.\n", encoding="utf-8")
        self.board.press(ord("a"))
        self.assertIn("didn't parse", joined(self.board.note(100)))

    def test_the_reviews_call_offers_its_recommendation_or_a_pass(self):
        self.store.save(Run(repo="r", key="1", repo_path="/", base="main", pipeline={"name": "x", "steps": [{"id": "ai-review", "kind": "agent"}]}, stands="stop", reason="The AI review needs your call. See /ai-review.md."))
        self.board.seen = None
        self.board.reload()
        self.board.press(ord("a"))
        card = joined(self.board.note(100))
        self.assertIn("› 1. Go with its recommendation", card)
        self.assertIn("Pass it as it is", card)
        self.assertNotIn("Run it again", card)
        self.assertEqual(self.sent(), ("retry", "r/1", "Agreed, go with your recommendation"))

    def test_several_questions_go_back_numbered(self):
        self.asked("plan asks: Overview: Two\n" + self.CARD.replace("Which one?", "One?") + "\n" + self.CARD.replace("Which one?", "Two?"))
        self.board.press(10)
        self.type_in("no")
        self.assertEqual(self.sent(), ("answer", "r/1", "One? Use v2. New, so it needs a port.\nTwo? no"))

    def test_a_question_with_no_recommendation_still_needs_words(self):
        self.asked("Which one?")
        self.assertNotIn("Agree", joined(self.board.note(100)))

    def test_a_question_in_the_old_lines_still_has_its_ask(self):
        self.store.save(Run(repo="r", key="1", repo_path="/", base="main", pipeline={"name": "x", "steps": [{"id": "plan", "kind": "agent"}]}, stands="wait", reason="plan asks: What: Two APIs\nAsk: Which one?"))
        self.board.seen = None
        self.board.reload()
        self.board.press(ord("a"))
        self.assertEqual(self.board.asking.question, "Which one?")
        self.assertIn("didn't parse", joined(self.board.note(100)))

    def test_up_and_down_choose_and_typing_chooses_your_own_words(self):
        self.at_gate()
        self.board.press(ord("a"))
        for _ in range(3):
            self.board.press(curses.KEY_DOWN)
        self.assertIn("› Say what to change", joined(self.board.note(100)))
        for _ in range(3):
            self.board.press(curses.KEY_UP)
        self.assertIn("› 1. Start building", joined(self.board.note(100)))
        self.type_in("rename it")
        self.assertIn("› Say what to change", joined(self.board.note(100)))

    def test_your_own_words_need_words(self):
        self.at_gate()
        self.board.press(ord("a"))
        for _ in range(3):
            self.board.press(curses.KEY_DOWN)
        self.board.press(10)
        self.assertIsNotNone(self.board.asking)

    def test_a_proposal_offers_do_skip_or_your_words(self):
        steps = [{"id": "sweep", "kind": "agent"}, {"id": "decide", "kind": "gate", "report": "sweep", "proposals": True, "go": "Do it", "change": "Tell the agent what to do instead"}]
        self.store.save(Run(repo="r", key="1", repo_path="/", base="main", pipeline={"name": "x", "steps": steps}, stands="wait", step=1, reason="1 of 2: Close 3?"))
        self.board.engine.proposal.return_value = "Why: Already done."
        self.board.engine._proposals.return_value = [{"action": "close", "key": "3", "why": "Already done."}]
        self.board.seen = None
        self.board.reload()
        self.board.press(ord("a"))
        text = joined(self.board.note(100))
        self.assertIn("1 of 2: Close 3?", text)
        self.assertIn("Already done.", text)
        self.assertIn("Close it", text)
        self.assertIn("Skip it", text)
        self.board.press(curses.KEY_DOWN)
        self.assertEqual(self.sent(), ("send-to", "r/1", "n"))

    def test_what_you_type_at_a_gate_sends_a_yes_or_a_no(self):
        steps = {
            "sweep-docs": {"id": "decide", "kind": "gate", "report": "write-up", "proposals": True},
            "analysis": {"id": "approve", "kind": "gate", "report": "write-up", "go": "Post it", "then": {"REJECTED": {"goto": "write-up"}}},
            "ticket": {"id": "release", "kind": "gate", "report": "write-up", "go": "They're done"},
        }
        self.board.engine.proposal.return_value = "Why: Already done."
        self.board.engine._proposals.return_value = [{"action": "close", "key": "3", "why": "Already done."}]
        for pipeline, typed, sent in (
            ("sweep-docs", "skip it", ("send-to", "r/1", "n")),
            ("sweep-docs", "Close it", ("approve", "r/1")),
            ("sweep-docs", "Keep it", ("send-to", "r/1", "Keep it")),
            ("analysis", "places: none", ("approve", "r/1", "places: none")),
            ("analysis", "Post it", ("approve", "r/1")),
            ("ticket", "waiting on data", ("approve", "r/1", "Waiting on data")),
            ("ticket", "It failed", ("send-to", "r/1", "It failed")),
        ):
            with self.subTest(pipeline=pipeline, typed=typed):
                made = {"name": pipeline, "steps": [{"id": "investigate", "kind": "agent"}, {"id": "write-up", "kind": "agent"}, steps[pipeline]]}
                self.store.save(Run(repo="r", key="1", repo_path="/", base="main", pipeline=made, stands="wait", step=2, reason="Go on?"))
                self.board.asking = self.board.seen = None
                self.board.reload()
                self.board.press(ord("a"))
                self.type_in(typed)
                self.assertEqual(self.sent(), sent)

    def at_a_push_decision(self):
        steps = [{"id": "fix-conflict", "kind": "agent"}, {"id": "ci", "kind": "ci"}]
        self.store.save(Run(repo="r", key="1", repo_path="/", base="main", pipeline={"name": "x", "steps": steps}, stands="wait", step=1, reason="The conflict fix is ready"))
        self.board.seen = None
        self.board.reload()
        self.board.press(ord("a"))

    def test_push_it_on_the_board_sends_approve(self):
        self.at_a_push_decision()
        self.assertEqual(self.sent(), ("approve", "r/1"))

    def test_words_at_a_push_decision_go_as_your_no(self):
        self.at_a_push_decision()
        self.type_in("keep five")
        self.assertEqual(self.sent(), ("send-to", "r/1", "keep five"))

    def test_a_learned_proposals_card_shows_the_runs_it_comes_from(self):
        self.question()
        self.board.engine.proposal.return_value = "Why: It keeps failing.\nFrom: 11, 12, 13"
        self.board.seen = None
        self.board.reload()
        self.board.press(ord("a"))
        self.assertIn("From: 11, 12, 13", joined(self.board.note(100)))

    def question(self, reason="1 of 2: Close 3?"):
        steps = [{"id": "sweep", "kind": "agent"}, {"id": "decide", "kind": "gate", "report": "sweep", "proposals": True}]
        found = Run(repo="r", key="1", repo_path="/", base="main", pipeline={"name": "x", "steps": steps}, stands="wait", step=1, reason=reason)
        self.store.save(found)
        self.board.engine.proposal.return_value = "Why: It's done."
        self.board.engine._proposals.return_value = [{"action": "close", "key": "3", "why": "Why."}] * 2
        self.board.seen = None
        self.board.reload()
        return found

    def test_the_next_question_opens_by_itself(self):
        self.question()
        self.board.press(ord("a"))
        self.sent()
        self.question("2 of 2: Close 4?")
        self.board.carry_on()
        self.assertEqual(self.board.asking.question, "2 of 2: Close 4?")
        self.assertEqual(self.board.typed, "")

    def test_it_waits_for_the_command_to_finish(self):
        self.question()
        self.board.press(ord("a"))
        self.sent()
        self.board.refreshing = True
        self.board.carry_on()
        self.assertIsNone(self.board.asking)
        self.assertEqual(list(self.board.follow), ["r/1"])

    def test_a_run_thats_done_says_so_and_moves_to_what_needs_you(self):
        self.question()
        self.board.press(ord("a"))
        self.sent()
        self.store.save(Run(repo="r", key="1", repo_path="/", base="main", pipeline=PIPELINE, stands="finished", landed="swept"))
        self.store.save(Run(repo="r", key="2", repo_path="/", base="main", pipeline=PIPELINE, stands="wait", reason="Next"))
        self.board.seen = None
        self.board.reload()
        self.board.carry_on()
        self.assertIsNone(self.board.asking)
        self.assertEqual(self.board.picked, ("r", "2"))
        self.assertIn("swept", self.board.footer().text)

    def test_a_failed_answer_stays_on_screen_rather_than_asking_on(self):
        self.question()
        self.tools.workshop.side_effect = ToolError("gh down")
        self.board.press(ord("a"))
        self.sent()
        self.board.carry_on()
        self.assertIsNone(self.board.asking)
        self.assertIn("gh down", joined(self.board.note(80)))

    def test_the_card_names_the_run_and_doesnt_dim_what_you_read(self):
        self.question()
        self.board.press(ord("a"))
        card = self.board.note(80)
        self.assertTrue(card[0].text.startswith("─ r/1 "))
        self.assertEqual(next(line for line in card if "It's done" in line.text).style, "")

    def test_no_workspace_means_no_g(self):
        self.store.save(Run(repo="r", key="1", repo_path="/", base="main", pipeline=PIPELINE, stands="wait", reason="x"))
        self.board.seen = None
        self.board.reload()
        self.assertNotIn("g workspace", self.board.footer().text)

    def test_a_blank_answer_at_a_gate_does_what_the_box_says(self):
        self.at_gate()
        self.board.press(ord("a"))
        self.assertIn("› 1. Start building", joined(self.board.note(80)))
        self.assertEqual(self.sent(), ("approve", "r/1"))

    def test_words_at_a_gate_send_it_back(self):
        self.at_gate()
        self.board.press(ord("a"))
        self.type_in("call it --whisper")
        self.assertEqual(self.sent(), ("send-to", "r/1", "call it --whisper"))

    def test_a_question_needs_words(self):
        steps = [{"id": "plan", "kind": "agent"}]
        self.store.save(Run(repo="r", key="1", repo_path="/", base="main", pipeline={"name": "x", "steps": steps}, stands="wait", reason="Which one?"))
        self.board.seen = None
        self.board.reload()
        self.board.press(ord("a"))
        self.assertIn("› Your answer", joined(self.board.note(80)))
        self.board.press(10)
        self.assertIsNotNone(self.board.asking)
        self.type_in("the first")
        self.assertEqual(self.sent(), ("answer", "r/1", "the first"))

    def test_a_drop_needs_no_reason(self):
        self.stopped()
        self.board.press(ord("d"))
        self.assertEqual(self.sent(), ("drop", "r/1"))

class Mouse(Keys):
    def test_a_drag_catches_up_in_one_go(self):
        self.board.grab = (1, 1)
        events = iter([(0, x, 5, 0, curses.REPORT_MOUSE_POSITION) for x in range(2, 40)])
        screen = Pasted(bytes())
        screen.data = [curses.KEY_MOUSE] * 38
        with mock.patch("workshop.board.curses.getmouse", side_effect=lambda: next(events)):
            self.board.drain(screen, 120)
        self.assertEqual(self.board.reach, (39, 5))

    def test_every_queued_wheel_notch_scrolls_before_the_one_redraw(self):
        screen = Pasted(bytes())
        screen.data = [curses.KEY_MOUSE] * 3
        with mock.patch("workshop.board.curses.getmouse", return_value=(0, 5, 5, 0, curses.BUTTON5_PRESSED)), mock.patch.object(self.board, "wheel") as wheel:
            self.board.drain(screen, 120)
        self.assertEqual(wheel.call_count, 3)

    def test_a_press_on_a_row_waits_for_its_release_before_the_redraw(self):
        self.board.grab = (1, 1)
        screen = Pasted(bytes())
        with mock.patch.object(screen, "timeout") as waited:
            self.board.drain(screen, 120)
        self.assertEqual(waited.call_args_list[0], mock.call(RELEASE_WAIT))

    def test_a_frame_builds_its_list_once(self):
        with mock.patch.object(self.board, "build", wraps=self.board.build) as built:
            self.drawn()
        self.assertEqual(built.call_count, len({c.args[0] for c in built.call_args_list}))
        self.assertIsNone(self.board.framed)

    def test_a_key_during_a_drag_isnt_lost(self):
        self.board.grab = (1, 1)
        screen = Pasted(b"j")
        with mock.patch("workshop.board.curses.ungetch") as back:
            self.board.drain(screen, 120)
        back.assert_called_once_with(ord("j"))

    def test_letting_go_during_a_drag_still_copies(self):
        self.board.grab = (1, 1)
        screen = Pasted(b"")
        screen.data = [curses.KEY_MOUSE]
        with mock.patch("workshop.board.curses.getmouse", return_value=(0, 30, 5, 0, curses.BUTTON1_RELEASED)), mock.patch.object(self.board, "copy_selection") as copied:
            self.board.drain(screen, 120)
        copied.assert_called_once()

    def test_a_selected_row_keeps_its_colour_on_the_selection_background(self):
        drawn = []
        screen = mock.Mock(addnstr=lambda y, x, text, size, attr: drawn.append((text, attr)))
        line = next(line for line in deliveries([run()], [], lambda r: "", 150) if line.run)
        self.board.put(screen, 3, line, collections.defaultdict(int, {"row-": 1, "row-dim": 2}), 200, True)
        self.assertTrue(any(attr == 2 for text, attr in drawn))
        self.assertEqual(drawn[-1][1], 1)

    def test_the_header_sits_below_a_gap(self):
        self.drawn()
        self.assertEqual(self.spot("tab:0")[1], 1)

    def test_the_status_line_is_the_bottom_row_under_the_keys(self):
        self.drawn()
        rows = {y: "".join(text for _, text in parts) for y, parts in self.board.painted.items()}
        self.assertIn("not updated yet", rows[29])
        self.assertIn("q quit", rows[27])
        self.assertNotIn(28, rows)  # a gap between the keys and the status line
        self.assertNotIn(2, rows)  # the gap under the tabs stays blank

    def test_clicking_a_tab_switches_to_it_even_from_a_run(self):
        self.board.press(10)
        self.drawn()
        x, y = self.spot("tab:2")
        self.tap(x + 1, y, 119)
        self.assertEqual((self.board.tab, self.board.open), (2, None))

    def test_a_tab_switches_on_the_press_even_if_the_release_lands_elsewhere(self):
        self.drawn()
        x, y = self.spot("tab:3")
        self.board.mouse(x + 1, y, curses.BUTTON1_PRESSED, 119)
        self.assertEqual(self.board.tab, 3)
        self.board.mouse(x + 6, y + 1, curses.BUTTON1_RELEASED, 119)
        self.assertEqual(self.board.tab, 3)
        self.tools.copy.assert_not_called()

    def test_clicking_a_row_opens_it(self):
        self.drawn()
        x, y = self.spot(("r", "2"))
        self.tap(x + 40, y, 119)
        self.assertEqual(self.board.open, ("r", "2"))

    def test_a_button_does_what_its_key_does(self):
        self.board.press(10)
        self.drawn()
        x, y = self.spot("key:27")
        self.tap(x, y, 119)
        self.assertIsNone(self.board.open)

    def test_the_quit_button_leaves(self):
        self.drawn()
        x, y = self.spot(f"key:{ord('q')}")
        self.assertFalse(self.tap(x, y, 119))

    def test_clicking_nothing_does_nothing(self):
        self.drawn()
        self.assertTrue(self.tap(100, 20, 119))
        self.assertIsNone(self.board.open)

    def test_the_wheel_moves_through_rows(self):
        self.board.mouse(0, 0, curses.BUTTON5_PRESSED, 119)
        self.assertEqual(self.board.selected(self.board.lines(149)), ("r", "2"))
        self.board.mouse(0, 0, curses.BUTTON4_PRESSED, 119)
        self.assertEqual(self.board.selected(self.board.lines(149)), ("r", "1"))

    def test_arrows_and_the_wheel_scroll_a_detail_opened_full_width(self):
        self.board.open = ("r", "1")
        self.board.press(curses.KEY_DOWN, 119)
        self.board.mouse(0, 0, curses.BUTTON5_PRESSED, 119)
        self.assertEqual(self.board.offset, 1 + WHEEL)
        self.board.press(curses.KEY_UP, 119)
        self.assertEqual(self.board.offset, WHEEL)

class Selecting(Keys):
    def paint(self, width=170):
        self.board.draw(Screen(width), collections.defaultdict(int))
        return width - 1

    def test_a_drag_copies_what_was_dragged_over_and_doesnt_click(self):
        self.paint(120)
        self.board.painted[6] = [(0, "hello world")]
        self.drag((0, 6), (4, 6))
        self.tools.copy.assert_called_once_with("hello")
        self.assertIsNone(self.board.open)
        self.assertIn("Copied 5", self.board.footer().text)

    def test_a_drag_across_rows_takes_the_whole_rows_between(self):
        self.paint(120)
        self.board.painted.update({6: [(0, "first line")], 7: [(0, "middle")], 8: [(0, "last line")]})
        self.drag((6, 6), (3, 8))
        self.tools.copy.assert_called_once_with("line\nmiddle\nlast")

    def test_wide_letters_take_two_cells(self):
        self.paint(120)
        self.board.painted[6] = [(0, "日本 ok"), (8, "next")]
        self.drag((0, 6), (11, 6))
        self.tools.copy.assert_called_once_with("日本 ok next")

    def test_a_drag_upwards_works_too(self):
        self.paint(120)
        self.board.painted[6] = [(0, "hello")]
        self.drag((4, 6), (0, 6))
        self.tools.copy.assert_called_once_with("hello")

    def test_a_drag_stays_in_the_column_it_began_in(self):
        self.paint()
        edge = self.board.edge
        self.board.painted[6] = [(0, "list side"), (edge + 2, "panel side")]
        self.drag((edge + 11, 6), (0, 6), 169)
        self.tools.copy.assert_called_once_with("panel side")

    def test_the_drag_shows_as_it_goes(self):
        screen = Screen(120)
        self.board.draw(screen, collections.defaultdict(int))
        self.board.mouse(0, 6, curses.BUTTON1_PRESSED, 119)
        self.board.mouse(9, 6, curses.REPORT_MOUSE_POSITION, 119)
        self.board.draw(screen, collections.defaultdict(int))
        self.assertEqual(screen.marked, [(6, 0, 10)])

    def test_a_shaky_click_is_still_a_click(self):
        self.paint(120)
        x, y = self.spot(("r", "2"))
        self.board.mouse(x + 5, y, curses.BUTTON1_PRESSED, 119)
        self.board.mouse(x + 6, y, curses.BUTTON1_RELEASED, 119)
        self.assertEqual(self.board.open, ("r", "2"))
        self.tools.copy.assert_not_called()

    def test_dragging_over_nothing_copies_nothing(self):
        self.paint(120)
        self.board.painted = {}
        self.drag((0, 20), (5, 20))
        self.tools.copy.assert_not_called()

    def test_a_failed_copy_says_why(self):
        self.tools.copy.side_effect = ToolError("wl-copy failed")
        self.paint(120)
        self.board.painted[6] = [(0, "hello")]
        self.drag((0, 6), (4, 6))
        self.assertIn("wl-copy failed", self.board.footer().text)

class Panel(Mouse):
    def wide(self):
        self.drawn(170)
        return 169

    def test_the_selected_item_shows_beside_the_list(self):
        self.assertIn("Workflow", joined(self.board.panel(self.wide())))

    def test_a_stopped_run_explains_itself_with_no_click(self):
        self.store.save(run("1", "stop", pane="w1:p1", reason="Stuck"))
        (self.store.files(run("1")) / "plan.md").write_text("The real reason\n", encoding="utf-8")
        self.board.seen = None
        self.board.reload()
        self.assertIn("The real reason", joined(self.board.panel(self.wide())))

    def test_a_narrow_window_keeps_one_column(self):
        self.assertFalse(self.board.panelled(120))

    def test_backlog_has_no_panel(self):
        self.board.press(curses.KEY_BTAB)
        self.assertFalse(self.board.panelled(169))

    def test_a_click_selects_rather_than_opens(self):
        width = self.wide()
        x, y = self.spot(("r", "2"))
        self.tap(x + 5, y, width)
        self.assertEqual((self.board.picked, self.board.open), (("r", "2"), None))

    def test_a_stopped_run_has_its_buttons_on_the_bottom_row_only(self):
        self.store.save(run("1", "stop", pane="w1:p1"))
        self.board.seen = None
        self.board.reload()
        width = self.wide()
        self.assertNotIn("d drop", joined(self.board.panel(width)))
        self.assertIn("d drop", self.board.footer(width).text)
        spots = [region for region in self.board.regions if region[3] == f"key:{ord('d')}"]
        self.tap(spots[0][1], spots[0][0], width)
        self.assertEqual(self.board.asking.command, "drop")

    def test_a_report_shows_in_the_panel_and_esc_closes_it(self):
        path = self.store.files(run("1")) / "plan.md"
        path.write_text("The plan\n", encoding="utf-8")
        width = self.wide()
        x, y = self.spot(("#file", str(path)))
        self.tap(x, y, width)
        self.assertIn("The plan", joined(self.board.panel(width)))
        self.assertIn("r/1", joined(self.board.lines(width)))
        self.board.press(27, width)
        self.assertEqual(self.board.viewing, "")

    def test_tab_leaves_the_report(self):
        self.board.viewing = "x"
        self.board.press(ord("\t"), 169)
        self.assertEqual(self.board.viewing, "")

    def test_moving_on_leaves_the_report(self):
        self.board.viewing = "x"
        self.board.press(curses.KEY_DOWN, 169)
        self.assertEqual(self.board.viewing, "")

    def test_the_wheel_over_the_panel_scrolls_it(self):
        width = self.wide()
        self.board.mouse(160, 10, curses.BUTTON5_PRESSED, width)
        self.assertEqual((self.board.side, self.board.selected(self.board.lines(width))), (3, ("r", "1")))

if __name__ == "__main__":
    unittest.main()
