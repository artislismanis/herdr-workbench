"""An open question from the Principal is a row on Now, and its card answers it: features/asks.md."""

import isolation  # noqa: F401
import json
import re
import unittest

from board_acceptance_world import DELIVERY, HOUR, NOW, TABS, WIDTH, World, joined_note, url

CARD = "Ask: {ask}\nWhy now: Two tables could hold them.\nOption 1: Use the existing table.\nOption 2: Add a new table.\nRecommendation: 2, it keeps them apart.\nHolds up: r/1 waits.\n"


class LeadQuestions(World):
    def ask(self, text="Which table holds widgets?"):
        (self.tmp / "card.md").write_text(CARD.format(ask=text), encoding="utf-8")
        code, out = self.cli("ask", str(self.tmp / "card.md"))
        self.assertEqual(code, 0)
        return re.search(r"\d+", out)[0]

    def questions(self, board, tab=NOW):
        board.reload()
        return [line for line in self.section(self.listing(board, tab), "Needs you") if line.ref[0] == "#ask"]

    def open_card(self, board):
        board.picked = self.questions(board)[0].ref
        board.press(ord("a"), WIDTH)
        self.assertIsNotNone(board.asking)

    def decided(self):
        return [(e["choice"], e["via"]) for e in self.store.history() if e["type"] == "decided"]

    def test_it_comes_and_goes_on_an_open_board(self):
        board = self.board()
        self.assertEqual(self.questions(board), [])
        number = self.ask()
        self.now += HOUR + 60  # the question is stamped by the real clock, which can be a second ahead
        self.assertRegex(self.questions(board)[0].text, rf"^ {number} .*\bask\b +Principal +Which table holds widgets\? .* 1h")
        self.assertEqual((self.count(board, "Now"), self.questions(board, DELIVERY)), (1, []))
        self.assertEqual(self.cli("decide", number, "1")[0], 0)
        self.assertEqual(self.questions(board), [])
        number = self.ask()
        self.assertEqual(len(self.questions(board)), 1)
        self.assertEqual(self.cli("ask", "drop", number)[0], 0)
        self.assertEqual(self.questions(board), [])

    def test_a_card_takes_an_option_and_your_own_words(self):
        board = self.board()
        self.ask()
        self.open_card(board)
        shown = joined_note(board)
        for text in ("Which table holds widgets?", "Why now: Two tables could hold them.", "2. Add a new table. (recommended)", "1. Use the existing table.", "Recommendation: it keeps them apart."):
            self.assertIn(text, shown)
        board.press(ord("1"), WIDTH)
        board.press(10, WIDTH)
        self.finish(board)
        self.assertEqual((self.decided(), self.questions(board)), ([("Use the existing table.", "card")], []))
        self.ask("And where do gadgets go?")
        self.open_card(board)
        for letter in "In a view":
            board.press(ord(letter), WIDTH)
        board.press(10, WIDTH)
        self.finish(board)
        self.assertEqual(self.decided()[1:], [("In a view", "card")])

    def test_an_answer_to_a_question_that_is_gone_changes_nothing_and_says_so(self):
        board = self.board()
        number = self.ask()
        self.open_card(board)
        self.assertEqual(self.cli("ask", "drop", number)[0], 0)
        self.ask("A later question?")
        board.press(10, WIDTH)
        self.assertIn(f"Decision {number} is gone, so that answer wasn't sent.", board.message)
        self.assertEqual((self.decided(), board.pending, board.asking, len(self.questions(board))), ([], [], None, 1))

    def test_the_other_keys_on_its_row(self):
        self.add("101", stands="wait", reason="Pick one.")
        board = self.board()
        self.ask()
        ref = self.questions(board)[0].ref
        for key in (ord("g"), ord("o"), ord("d"), ord("M")):
            board.picked = ref
            board.press(key, WIDTH)
            self.assertEqual((board.asking, board.pending), (None, []), chr(key))
        self.open_card(board)
        board.press(ord("\t"), WIDTH)
        self.assertEqual((board.asking.key, board.picked), ("r/101", ("r", "101")))
        board.press(ord("\t"), WIDTH)
        self.assertEqual(board.picked, ref)
        board.press(27, WIDTH)
        board.enter(ref)
        self.assertIn("Holds up: r/1 waits.", "\n".join(line.text for line in board.detail(board.open, WIDTH)))
        self.assertEqual(board.focused, None)

    def test_z_puts_it_aside(self):
        board = self.board()
        self.ask()
        self.snooze(board, NOW, self.questions(board)[0].ref, "hour")
        self.assertEqual((self.questions(board), self.count(board, "Now")), ([], 0))
        self.now += 2 * HOUR
        self.assertEqual(len(self.questions(self.board())), 1)

    def test_it_is_reminded_and_the_notice_opens_on_it(self):
        self.ask()
        self.look()
        self.now += 2 * HOUR
        board = self.look()
        self.assertEqual(self.reminded(), {"Principal"})
        self.assertEqual((TABS[board.tab], board.picked[0]), ("Now", "#ask"))

    def test_it_adds_no_chip_and_stays_under_one(self):
        self.add("101", stands="wait", reason="Pick one.")
        board = self.board()
        self.ask()
        self.questions(board)
        self.assertEqual(board.repo_chips(), [], "one repo waits, so there is nothing to choose between")
        board.filter = "r"
        self.assertEqual(len(self.questions(board)), 1)

    def test_a_question_that_names_a_pr_is_still_in_the_list_with_a_hold(self):
        self.add("926", stands="wait", pr=url(926), reason="Pick one.", hold_reason="later")
        self.ask()
        code, out = self.cli("needs-you", "--json")
        self.assertEqual((code, sorted(one["kind"] for one in json.loads(out)["decisions"])), (0, ["lead", "stop"]))


if __name__ == "__main__":
    unittest.main()
