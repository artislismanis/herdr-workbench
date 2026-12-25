"""The right side of the board opens on what a row asks: features/question_first.md."""

import isolation  # noqa: F401
import collections
import curses
import json
import random
import re
import unittest
from unittest import mock

from board_acceptance_world import DELIVERY, NOW, OPERATE, REVIEW, World, url
from test_board_keys import Screen
from test_card import GOOD
from workshop import stopcards
from workshop.boardview import columns, wrapped
from workshop.engine_base import DROPPED, MERGES, MERGING
from workshop.stopcards import ACCEPTS_HOOKS, numbered

WIDE = 169
CTRL_D, ENTER = 4, 10
BELOW = "─ Steps, log and cost ─"
LEAD = "Ask: Which table holds widgets?\nWhy now: Two tables could hold them.\nOption 1: Use the existing table.\nOption 2: Add a new table.\nRecommendation: 2, it keeps them apart.\nHolds up: r/1 waits.\n"
SWAPPED = "tasks asks: " + GOOD.replace("Recommendation: 1,", "Recommendation: 2,")
TWO = "tasks asks: " + GOOD + GOOD.replace("Store widgets in the existing table?", "Ship it now?")


class Side(World):
    def shown(self, board, ref=None):
        """The right side, as rows of text, with `ref` picked."""
        board.picked = ref or board.picked
        return [line.text.rstrip() for line in board.panel(WIDE)]

    def question(self, board, ref=None):
        rows = self.shown(board, ref)
        return "\n".join(rows[: next((n for n, row in enumerate(rows) if row.startswith(BELOW)), len(rows))])

    def number(self, board, key):
        return next(one.number for one in board.decisions if one.key == key)

    def report(self, run, text="The findings."):
        path = self.store.files(run) / f"{run.current['id']}.md"
        path.write_text(text, encoding="utf-8")
        return path

    def ask_lead(self):
        (self.tmp / "card.md").write_text(LEAD, encoding="utf-8")
        self.assertEqual(self.cli("ask", str(self.tmp / "card.md"))[0], 0)

    def click(self, board, wanted):
        board.draw(Screen(WIDE + 1), collections.defaultdict(int))
        x, y = next((left, top) for top, left, _, action in board.regions if action == wanted)
        board.mouse(x, y, curses.BUTTON1_PRESSED, WIDE)
        board.mouse(x, y, curses.BUTTON1_RELEASED, WIDE)

    def test_a_move_by_key_changes_the_right_side_on_each_tab(self):
        self.add("1", status="parked", reason="First stop.")
        self.add("2", status="parked", reason="Second stop.")
        self.add("3", status="parked", reason="Third stop.", reviewing=True, pr=url(3))
        self.add("4", status="parked", reason="Fourth stop.", reviewing=True, pr=url(4))
        self.pr(3), self.pr(4)
        self.at_release("5", merged_by="ann"), self.at_release("6", merged_by="ann")
        board = self.board()
        for tab in (NOW, DELIVERY, REVIEW, OPERATE):
            with self.subTest(tab):
                board.tab, board.picked = tab, None
                first = self.question(board)
                board.press(curses.KEY_DOWN, WIDE)
                second = self.question(board)
                board.press(curses.KEY_UP, WIDE)
                self.assertRegex(second, r"^\d+  \w")
                self.assertNotEqual(first, second)
                self.assertEqual(self.question(board), first)
        self.assertNotIn("peeked", [e.get("what") for e in self.store.history()])

    def test_a_stop_opens_on_its_question_and_the_rest_comes_below(self):
        run = self.add("1", status="parked", step=1, reason="The verify step failed.\nTwo tests broke.")
        self.report(run, "## Needs you\n\n- Look at the log\n")
        board = self.board()
        rows = self.shown(board, ("r", "1"))
        self.assertEqual(rows[:2], [f"{self.number(board, '1')}  The verify step failed.", "r/1  Ticket 1"])
        order = ["Why now: Two tests broke.", "› 1. Run it again (recommended): may clear", "  2. Send it back to an earlier step: can fix", "  3. Drop it: frees", "  4. Talk it through", "Recommendation: the first row", " a answer ", BELOW, "r/1  Ticket 1", "▌ Needs you", "  - Look at the log", "─ Workflow", "─ Log"]
        at = 1
        for text in order:
            at = next(n for n, row in enumerate(rows) if n > at and row.startswith(text))

    def test_the_numbers_are_those_of_the_card(self):
        """Many cards, with the options and the recommendation of an agent in any order, and stops of workshop."""
        rng = random.Random(1158)
        for n in range(40):
            options = rng.sample(range(1, 10), rng.randint(1, 3))
            card = "Ask: Which one?\nWhy now: It is due.\n" + "".join(f"Option {at}: Take way {at}.\n" for at in options) + f"Recommendation: {rng.choice(options)}, it is tested.\n"
            stop = {"status": "waiting", "reason": f"tasks asks: {card * rng.randint(1, 3)}"} if rng.random() < 0.7 else {"status": "parked", "step": rng.randint(0, 3), "reason": "It broke."}
            self.add("1", **stop)
            self.log("1", stop["status"], 0, reason=str(n))
            board = self.board()
            with self.subTest(n):
                found = re.findall(r"^[› ] (\d+)\. (.+)$", self.question(board, ("r", "1")), re.MULTILINE)
                cards = board.answers(board.runs[0])
                wanted = [(str(at), label) for one in cards for at, (label, _, _) in zip(numbered(one), one.options)]
                self.assertEqual([at for at, _ in found], [at for at, _ in wanted])
                self.assertTrue(all(label.startswith(text) for (_, text), (_, label) in zip(found, wanted)))

    def test_an_agents_option_stands_in_full_with_the_picked_one_first(self):
        self.add("1", status="waiting", reason=SWAPPED.replace("Add a new table.", "Add a new table. " + "and more " * 4))
        board = self.board()
        text = self.question(board, ("r", "1"))
        self.assertLess(text.index("› 2. Add a new table."), text.index("  1. Use the existing table."))
        self.assertEqual(text.count("and more"), 4)
        self.assertNotIn("…", text)

    def test_several_questions_come_in_order_each_with_its_options(self):
        self.add("1", status="waiting", reason=TWO)
        text = self.question(self.board(), ("r", "1"))
        first, second = text.index("1 of 2: Store widgets"), text.index("2 of 2: Ship it now?")
        self.assertTrue(first < text.index("Use the existing table.") < second < text.rindex("Use the existing table."))

    def test_a_pr_whose_run_asks_and_its_run_open_on_the_same_question(self):
        self.add("1", status="waiting", reason=SWAPPED, reviewing=True, pr=url(7))
        self.pr(7)
        board = self.board()
        text = self.question(board, ("#pr", url(7)))
        self.assertRegex(text, r"^\d+  Store widgets in the existing table\?\nr/1  Ticket 1\n")
        self.assertIn(" t talk", text)
        self.assertIn("#7  Change 7", "\n".join(self.shown(board)))
        self.assertEqual(self.question(board, ("#pr", url(7))).splitlines()[0], board.detail(("r", "1"), 90)[0].text)

    def test_the_list_the_right_side_and_a_agree_with_many_runs_on_one_pr(self):
        """Any mix of a delivery, a fix, a reply and a review, each at any place. You gave your go on what one of them lists."""
        rng = random.Random(1158)
        stops = (dict(status="parked", step=1), dict(status="waiting"), dict(status="running"), dict(status="running", your_turn=True), dict(status="done"))
        kinds = {"1": {"opened": True}, "ci-7": {"fixing": True}, "reply-7": {"replying": True}, "review-7": {"reviewing": True}}
        opened = none = 0
        for n in range(90):
            chosen = rng.sample(sorted(kinds), rng.randint(2, 4))
            for run in self.store.all():
                self.store.path("r", run.key).unlink()
            for key in chosen:
                self.add(key, pr=url(7), reason=f"{key} broke.", **rng.choice(stops), **kinds[key])
            given = rng.choice(["", *chosen])
            for run in self.store.all():
                (self.store.files(run) / MERGES).write_text(url(8) + "\n" if run.key == given else "", encoding="utf-8")
            self.store.write(MERGING, {url(8): {"run": f"r/{given}"}} if given else {})
            self.pr(7, mine=True, state="open")
            board = self.board()
            for row in [row for row in board.standing().rows if row.group == "Needs you"]:
                with self.subTest(n, runs=[(run.key, run.status, run.your_turn) for run in board.runs], given=given, ref=row.ref):
                    text = self.question(board, row.ref)
                    if row.asked:
                        self.assertTrue(text.startswith(f"{row.asked.number}  "))
                        self.assertIn(row.asked.run, (None, board.run_of(row.ref)))
                    board.press(ord("a"), WIDE)
                    self.assertEqual(" a answer" in text, bool(board.asking))
                    if board.asking and row.asked:
                        opened += 1
                        self.assertIn(board.asking.question, text)
                    elif board.asking:
                        none += 1
                        self.assertEqual(board.asking.key, f"r/{given}")
                    if not row.asked:
                        self.assertNotRegex(text, r"(?m)^[› ] \d+\. ")
                    if board.asking:
                        board.press(27, WIDE)
        self.assertGreater(opened, 20)
        self.assertGreater(none, 5)

    def test_a_fix_at_work_hides_the_question_of_its_ticket(self):
        self.add("1", status="parked", step=1, reason="The delivery broke.", opened=True, pr=url(7))
        self.add("ci-7", status="running", fixing=True, pr=url(7))
        self.pr(7, mine=True, state="open")
        board = self.board()
        [row] = [row for row in board.standing().rows if row.group == "Needs you"]
        text = self.question(board, row.ref)
        self.assertIsNone(row.asked)
        self.assertNotRegex(text, r"^\d+  |(?m:^[› ] \d+\. )| a answer")
        self.click(board, row.ref)
        self.assertNotIn("peeked", [e.get("what") for e in self.store.history()])
        self.assertIn("The delivery broke.", self.cli("needs-you")[1])

    def test_the_merge_of_a_pr_is_not_asked_where_a_opens_the_card_of_its_fix(self):
        fix = self.add("ci-7", status="waiting", reason="tasks asks: " + GOOD, fixing=True, pr=url(7))
        (self.store.files(fix) / MERGES).write_text(url(8) + "\n", encoding="utf-8")
        self.store.write(MERGING, {url(8): {"run": "r/ci-7"}})
        self.add("reply-7", status="parked", reason="The reply broke.", replying=True, pr=url(7))
        self.store.write(DROPPED, {url(7): {"why": "Checks failed.", "run": "", "told": True}})
        self.pr(7, mine=True, state="open")
        board = self.board()
        self.assertIn("Merge it?", " ".join(one.ask for one in board.decisions))
        text = self.question(board, ("#pr", url(7)))
        self.assertNotRegex(text, r"Merge it\?|(?m:^[› ] \d+\. )")
        self.assertIn(" a answer", text)

    def test_the_merge_of_a_pr_is_not_asked_while_its_fix_is_at_work(self):
        self.add("1", status="parked", step=1, reason="The delivery broke.", opened=True, pr=url(7))
        self.add("ci-7", status="running", fixing=True, pr=url(7))
        self.store.write(DROPPED, {url(7): {"why": "Checks failed.", "run": "", "told": True}})
        self.pr(7, mine=True, state="open")
        board = self.board()
        self.assertIn("Merge it?", " ".join(one.ask for one in board.decisions))
        [row] = [row for row in board.standing().rows if row.group == "Needs you"]
        self.assertNotRegex(self.question(board, row.ref), r"Merge it\?|(?m:^[› ] \d+\. )| a answer")

    def test_a_pr_that_a_fix_lists_has_no_question_of_the_fix(self):
        fix = self.add("ci-7", status="waiting", reason="tasks asks: " + GOOD, fixing=True, pr=url(7))
        (self.store.files(fix) / MERGES).write_text(url(8) + "\n", encoding="utf-8")
        self.pr(7, mine=True, state="open"), self.pr(8, mine=True, state="approved")
        board = self.board()
        self.assertIn("Store widgets", self.question(board, ("#pr", url(7))))
        self.assertIn(("#pr", url(8)), [row.ref for row in board.standing().rows if row.group == "Needs you"])
        self.assertNotRegex(self.question(board, ("#pr", url(8))), r"Store widgets|(?m:^[› ] \d+\. )")

    def test_a_drafted_reply_comes_before_the_stop_of_its_ticket(self):
        self.add("1", status="parked", reason="The delivery broke.", opened=True, pr=url(7))
        self.add("reply-7", status="done", replying=True, pr=url(7))
        self.pr(7, mine=True, state="open")
        board = self.board()
        self.assertEqual(board.run_of(("#pr", url(7))).key, "reply-7")
        self.assertIn("reply-7 has a draft waiting for you to post", self.question(board, ("#pr", url(7))))

    def test_a_card_that_did_not_parse_points_to_the_report_below(self):
        run = self.add("1", status="parked", step=1, reason="It broke.")
        self.report(run, "## Decision\n\n" + GOOD.replace("Recommendation: 1,", "Recommendation: 7,"))
        board = self.board()
        self.assertIn("The card didn't parse, so read the full report below.", self.question(board, ("r", "1")))
        self.assertIn(BELOW, "\n".join(self.shown(board)))

    def test_the_question_your_answer_goes_to_comes_under_the_options(self):
        reason = "tasks asks: " + GOOD
        run = self.add("1", status="waiting", reason=reason)
        (self.store.files(run) / "lead.json").write_text(json.dumps({"question": reason, "answer": "", "rule": "", "suggest": "", "card": LEAD.replace("Holds up: r/1 waits.\n", "").replace("Recommendation: 2,", "Recommendation: 1,")}), encoding="utf-8")
        text = " ".join(self.question(self.board(), ("r", "1")).split())
        self.assertIn("Which table holds widgets?", text)
        self.assertLess(text.index("2. Add a new table."), text.index("Your answer goes to: Store widgets in the existing table?"))

    def test_a_question_from_the_lead_keeps_its_holds_up_line(self):
        self.ask_lead()
        board = self.board()
        ref = next(row.ref for row in board.standing().rows if row.ref[0] == "#ask")
        text = "\n".join(self.shown(board, ref))
        for part in ("Which table holds widgets?", "Why now: Two tables", "› 2. Add a new table. (recommended)\n  1. Use the existing", "Recommendation: it keeps them apart.\nHolds up: r/1 waits.", " a answer"):
            self.assertIn(part, text)
        self.assertNotIn("t talk", text)
        self.assertNotIn(BELOW, text)
        self.click(board, ref)
        self.assertNotIn("peeked", [e.get("what") for e in self.store.history()])
        self.click(board, f"key:{ord('a')}")
        self.assertEqual(board.asking.question, "Which table holds widgets?")

    def test_a_red_base_and_a_draft_have_a_number_and_no_options(self):
        self.store.write("base-merges.json", {url(5): {"slug": "o/r", "repo": "r", "branch": "main", "commit": "abc", "at": self.now, "red_at": self.now, "red": ["build"]}})
        self.pr(6, mine=True, state="draft")
        board = self.board()
        for number, asks, why in ((5, "main is red since #5. Fix it?", "CI on main failed"), (6, "Take #6, Change 6, out of draft?", "")):
            with self.subTest(number):
                text = self.question(board, ("#pr", url(number)))
                self.assertRegex(text, rf"^\d+  {re.escape(asks)}\n{url(number)}\n\nWhy now: {why}")
                self.assertNotRegex(text, r"(?m)^[› ] \d+\. |answer")

    def test_a_row_that_waits_by_itself_has_no_question(self):
        self.add("1", status="parked", reason="It broke.", hold_reason="later")
        board = self.board()
        rows = self.shown(board, ("r", "1"))
        self.assertEqual(rows[0], "r/1  Ticket 1")
        self.assertNotIn(BELOW, "\n".join(rows))

    def test_each_key_under_the_question_works_by_key_and_by_click(self):
        run = self.add("1", status="parked", step=1, reason="It broke.", worktree=str(self.tmp))
        path = self.report(run)
        self.tools.diff = [("a.py", 1, 0)]
        for by in ("key", "click"):
            for key, check in (
                (ord("a"), lambda b: self.assertEqual((b.asking.question, b.choice), ("It broke.", 0))),
                (ord("t"), lambda b: self.assertEqual(b.asking.options[b.choice][1], "talk")),
                (ord("v"), lambda b: self.assertEqual((b.viewing, b.asking), (str(path), None))),
                (CTRL_D, lambda b: self.assertEqual((self.tools.focused, b.pending[:1]), ("w1:p1", [("review", "r/1")]))),
            ):
                with self.subTest(by=by, key=key), mock.patch("workshop.board.threading.Thread"):
                    self.tools.focused, board = "", self.board()
                    self.shown(board, ("r", "1"))
                    board.press(key, WIDE) if by == "key" else self.click(board, f"key:{key}")
                    check(board)
        board = self.board()
        board.press(ord("v"), WIDE)
        self.assertIn("The findings.", "\n".join(self.shown(board)))
        board.press(27, WIDE)
        self.assertIn("It broke.", self.question(board))

    def test_t_then_enter_starts_the_talk_and_keeps_your_draft(self):
        self.add("1", status="parked", reason="It broke.")
        board = self.board()
        board.press(ord("a"), WIDE)
        for letter in "hold":
            board.press(ord(letter), WIDE)
        board.press(27, WIDE)
        with mock.patch("workshop.board.threading.Thread"):
            board.press(ord("t"), WIDE)
            self.assertEqual((board.typed, board.pending), ("hold", []))
            board.press(ENTER, WIDE)
        self.assertEqual(board.pending, [("talk", "r/1")])

    def test_a_key_shows_only_where_it_has_something_to_open(self):
        run = self.add("1", status="parked", step=1, reason="It broke.")
        board = self.board()
        text = self.question(board, ("r", "1"))
        self.assertIn(" a answer   t talk", text)
        self.assertNotRegex(text, "v report|diff")
        board.press(ord("v"), WIDE)
        self.assertEqual((board.viewing, board.message), ("", ""))
        board.press(CTRL_D, WIDE)
        self.assertEqual((board.message, board.pending), ("r/1 has no diff to open.", []))
        self.report(run)
        self.assertIn(" v report", self.question(board))

    def test_no_key_shows_while_you_type_as_a_click_would_add_its_letter(self):
        self.add("1", status="parked", reason="It broke.")
        board = self.board()
        for key in (ord("a"), ord("/")):
            board.press(key, WIDE)
            board.picked = ("r", "1")
            self.assertNotIn("t talk", self.question(board))
            board.press(27, WIDE)
        self.assertIn("t talk", self.question(board))

    def test_the_keys_do_nothing_on_a_run_at_work(self):
        self.add("1", status="running", worktree=str(self.tmp))
        board = self.board()
        board.picked = ("r", "1")
        for key in (ord("t"), ord("v"), CTRL_D):
            board.press(key, WIDE)
        self.assertEqual((board.asking, board.viewing, board.message, board.pending), (None, "", "", []))

    def test_a_guard_stop_has_no_advice_here_or_on_the_list(self):
        run = self.add("1", status="parked", step=1, reason=".claude/settings.json adds or changes hooks, which run outside the deny list.", reason_code="rule", hooks_pending=["abc"])
        self.report(run, "## Decision\n\n" + GOOD)
        board = self.board()
        text = self.question(board, ("r", "1"))
        self.assertIn(f"  1. Run it again: {ACCEPTS_HOOKS}", text)
        self.assertIn("Recommendation: none, as a guard made this stop.", text)
        self.assertNotRegex(text, r"›|\(recommended\)|table")
        [one] = json.loads(self.cli("needs-you", "--json")[1])["decisions"]
        self.assertIsNone(one["recommendation"]["option"])
        with mock.patch.object(self.engine, "retry") as sent:
            self.assertEqual(self.cli("decide", str(one["number"]), "yes")[0], 1)
        sent.assert_not_called()

    def test_a_card_that_cant_be_read_says_so_and_the_board_still_draws(self):
        run = self.add("1", status="parked", step=1, reason="It broke.")
        (self.store.files(run) / f"{run.current['id']}.md").mkdir()
        board = self.board()
        text = "\n".join(self.shown(board, ("r", "1")))
        self.assertRegex(text, r"^\d+  It broke\.\nr/1  Ticket 1\n\nWhy now: Its card can't be read: ")
        self.assertIn("The rest can't be read: ", text)
        self.assertNotIn("a answer", text)
        for key in (ord("a"), ord("t")):
            board.press(key, WIDE)
            self.assertIn("The card of r/1 can't be read: ", board.message)
        board.draw(Screen(WIDE + 1), collections.defaultdict(int))

    def test_odd_text_wraps_inside_the_right_side(self):
        for name, odd in (("control", "a\x1b[31m\x07b\u200b" * 30), ("long word", "x" * 900), ("chinese", "你好世界" * 90), ("mixed", "é你a" * 90)):
            with self.subTest(name):
                self.add("1", status="waiting", reason="tasks asks: " + GOOD.replace("No migration", odd))
                board = self.board()
                board.picked = ("r", "1")
                size = WIDE - board.list_width(WIDE) - 3
                lines = board.panel(WIDE)
                self.assertLessEqual(max(columns(line.text) for line in lines), size)
                self.assertTrue(all(line.text.isprintable() for line in lines))

    def test_no_wrapped_row_is_wider_than_asked_and_no_letter_is_lost(self):
        rng = random.Random(1158)
        for _ in range(500):
            text, width = "".join(rng.choices("ab -é你界\u0301", k=rng.randint(0, 120))), rng.randint(20, 40)
            rows = [line.text for line in wrapped(text, width)]
            self.assertTrue(all(columns(row) <= width for row in rows), (text, width))
            self.assertEqual("".join("".join(rows).split()), "".join(text.split()))

    def test_an_old_question_opens_the_card_of_the_stop_it_is_at_now(self):
        self.add("1", status="parked", reason="It broke.")
        board = self.board()
        self.change("1", reason="It broke again.")
        self.assertIn("It broke.", self.question(board, ("r", "1")))
        board.reload()
        board.press(ord("a"), WIDE)
        self.assertEqual((board.asking.question, board.pending), ("It broke again.", []))

    def test_a_draw_builds_no_card_and_asks_git_nothing(self):
        self.add("1", status="parked", step=1, reason="It broke.", worktree=str(self.tmp))
        board = self.board()
        with mock.patch.object(stopcards, "cards", wraps=stopcards.cards) as built, mock.patch("workshop.features.asks.cards") as listed, mock.patch.object(self.tools, "changed_lines") as lines, mock.patch.object(self.tools, "changes") as changes:
            for _ in range(2):
                board.draw(Screen(WIDE + 1), collections.defaultdict(int))
        self.assertIn("It broke.", self.question(board))
        self.assertEqual([one.call_count for one in (built, listed, lines, changes)], [0, 0, 0, 0])


del World  # or its own tests would run here too


if __name__ == "__main__":
    unittest.main()
