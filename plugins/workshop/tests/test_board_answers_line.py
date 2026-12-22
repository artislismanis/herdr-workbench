import isolation  # noqa: F401
import collections
import json
import unittest

import workshop.engine  # noqa: F401
import test_board_keys
from board_fakes import run

ASK = "Store widgets in the existing table?"
CARD = f"Ask: {ASK}\nWhy now: Only one table exists.\nOption 1: Use the existing table.\nOption 2: Add a new table.\nRecommendation: 1, nothing else reads it.\n"


class Painted(test_board_keys.Screen):
    """A window of 24 rows that keeps what was drawn."""

    def __init__(self, width):
        super().__init__(width)
        self.rows = collections.defaultdict(str)

    def getmaxyx(self):
        return 24, self.width

    def addnstr(self, y, x, text, size, attr):
        self.rows[y] += text[:size]


class AnswersLine(unittest.TestCase):
    setUp = test_board_keys.Keys.setUp

    def test_a_long_lead_ask_leaves_the_agent_ask_on_screen(self):
        reason = "Dev asks: " + CARD
        found = run("1", "waiting", reason=reason, step=0)
        found.pipeline = {"name": "x", "steps": [{"id": "plan", "kind": "agent"}]}
        self.store.save(found)
        lead = CARD.replace(ASK, "Add " + "x" * 2000 + "?")
        (self.store.files(found) / "lead.json").write_text(json.dumps({"question": reason, "answer": "", "rule": "", "suggest": "", "card": lead}), encoding="utf-8")
        self.board.seen = None
        self.board.reload()
        self.board.press(ord("a"))
        self.assertTrue(self.board.asking.question.startswith("Add xxxx"))
        screen = Painted(57)
        self.board.paint(screen, collections.defaultdict(int))
        text = " ".join(screen.rows[y].strip() for y in sorted(screen.rows))
        self.assertIn(f"Your answer goes to: {ASK}", text)
        self.assertIn("› 1. Use the existing table.", text)


if __name__ == "__main__":
    unittest.main()
