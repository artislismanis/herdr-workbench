import isolation  # noqa: F401
import collections

import test_board_lead_series
from test_board_keys import Screen
from test_board_lead_series import FIRST, SECOND


class Painted(Screen):
    """A window of 24 rows that keeps what was drawn on each."""

    def __init__(self, width=80):
        super().__init__(width)
        self.rows = collections.defaultdict(str)

    def getmaxyx(self):
        return 24, self.width

    def addnstr(self, y, x, text, size, attr):
        self.rows[y] += text[:size]

    def text(self):
        return " ".join(self.rows[y].strip() for y in sorted(self.rows))


class KeepOfferHeight(test_board_lead_series.LeadSeries):
    def drawn(self, width=80):
        screen = Painted(width)
        self.board.paint(screen, collections.defaultdict(int))
        return screen.text()

    def fresh(self):
        self.tearDown()
        self.doCleanups()
        self.setUp()

    def kept(self, cards, *asks):
        self.led(cards, cards)
        if len(asks) > 1:
            self.answer("yes")
        self.board.insert("\n".join([" ".join(["word"] * 300), *["and this"] * 30]))  # as a paste goes in
        self.sent()
        self.board.follow_up()
        text = self.drawn()
        self.assertIn("Keep that as a standing decision", text)
        for ask in asks:
            self.assertIn(ask, text.split("Keep that as a standing decision")[1])

    def test_a_long_answer_leaves_the_agent_ask_on_screen(self):
        with self.subTest("keep offer of one card"):
            self.kept(FIRST, "Store widgets in the existing table?")
        self.fresh()
        with self.subTest("keep offer of a series"):
            self.kept(FIRST + SECOND, "Store widgets in the existing table?", "Keep the old API?")
        self.fresh()
        with self.subTest("question card"):
            long = " ".join(["table"] * 19)
            card = FIRST.replace("Use the existing table.", long).replace("Add a new table.", f"{long}\nOption 3: {long}")
            self.led(card, card.replace("Store widgets in the existing table?", "Add a new table for widgets?"))
            self.board.insert("\n".join(["a"] * 6))
            self.assertIn("Your answer goes to: Store widgets in the existing table?", self.drawn(57))
