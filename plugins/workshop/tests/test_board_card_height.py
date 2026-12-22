import isolation  # noqa: F401
import collections
import curses
import json
import unittest

import workshop.engine  # noqa: F401
import test_board_keys
from board_fakes import run

CARD = """Ask: Should widgets go into the existing table or a new one?
Why now: The export needs somewhere to write before the build starts.
Why now: Only one table exists and two other jobs read it.
Why now: A later move would mean copying every row across again.
Option 1: Use the existing table, which needs no migration but grows it.
Option 2: Add a new table, which keeps things apart but needs a migration.
Option 3: Write both for now, which is safe but costs twice the storage.
Recommendation: 1, nothing else reads the new columns so it is safe.
"""


class Painted(test_board_keys.Screen):
    """A window of 24 rows that keeps what was drawn."""

    def __init__(self, width):
        super().__init__(width)
        self.rows = collections.defaultdict(str)

    def getmaxyx(self):
        return 24, self.width

    def addnstr(self, y, x, text, size, attr):
        self.rows[y] += text[:size]


class CardHeight(unittest.TestCase):
    setUp = test_board_keys.Keys.setUp
    type_in = test_board_keys.Keys.type_in
    sent = test_board_keys.Keys.sent

    def opened(self, reason):
        found = run("1", "waiting", reason=reason, step=0)
        found.pipeline = {"name": "x", "steps": [{"id": "plan", "kind": "agent"}]}
        self.store.save(found)
        (self.store.files(found) / "lead.json").write_text(json.dumps({"question": reason, "answer": ""}), encoding="utf-8")
        self.board.seen = None
        self.board.reload()
        self.board.press(ord("a"))

    def drawn_at_57(self):
        screen = Painted(57)
        self.board.paint(screen, collections.defaultdict(int))
        return " ".join(screen.rows[y].strip() for y in sorted(screen.rows))

    def test_a_tall_card_keeps_its_question_on_screen(self):
        with self.subTest("an ordinary card"):
            self.opened("Dev asks: " + CARD)
            text = self.drawn_at_57()
            self.assertIn("Should widgets go into the", text)
            self.assertIn("› 1. Use the existing table", text)
            self.board.press(27)
        with self.subTest("a picked option taller than the window"):
            self.opened("Dev asks: " + CARD.replace("Add a new table, which keeps things apart but needs a migration.", "x" * 2000))
            self.board.press(curses.KEY_DOWN)
            text = self.drawn_at_57()
            self.assertIn("Should widgets go into the", text)
            self.assertIn("› 2. xxxx", text)
            self.board.press(27)
            self.board.drafts.clear()
        with self.subTest("the keep offer of a long plain question"):
            self.opened("Dev asks: " + " ".join(["Should we move the widgets table now or later"] * 24) + "?")
            self.type_in("yes")
            self.sent()
            self.board.follow_up()
            text = self.drawn_at_57()
            self.assertIn("Keep that as a standing", text)
            self.assertIn("Should we move the widgets", text)
            self.assertIn("Keep it", text)

    def test_the_links_and_numbers_give_way_to_the_ask_and_the_picked_option(self):
        self.opened("Dev asks: " + CARD)
        (self.store.files(self.board.runs[0]) / "plan.md").write_text("line\n" * 100, encoding="utf-8")
        self.board.press(27)
        self.board.press(ord("a"))
        self.board.press(18)
        text = self.drawn_at_57()
        self.assertIn("line line", text)
        self.assertIn("Should widgets go into the", text)
        self.assertIn("› 1. Use the existing table", text)

    def test_the_links_go_before_any_option_row(self):
        self.opened("Dev asks: " + CARD)
        for height in range(len(self.board.note(56)), 0, -1):
            text = " ".join(part.text for line in self.board.note(56, height) for part in line.spans)
            if "^G run" not in text:
                break
        for row in ("› 1. Use the existing", "2. Add a new table", "3. Write both"):
            self.assertIn(row, text)


if __name__ == "__main__":
    unittest.main()
