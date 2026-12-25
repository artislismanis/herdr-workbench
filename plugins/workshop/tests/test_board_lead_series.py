import isolation  # noqa: F401
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import workshop.engine  # noqa: E402,F401
from test_board_keys import Keys  # noqa: E402
from board_fakes import run  # noqa: E402

FIRST = "Ask: Store widgets in the existing table?\nWhy now: Only one table exists.\nOption 1: Use the existing table.\nOption 2: Add a new table.\nRecommendation: 1, nothing else reads it.\n"
SECOND = "Ask: Keep the old API?\nWhy now: One client calls it.\nOption 1: Keep it.\nOption 2: Remove it.\nRecommendation: 1, a client needs it.\n"


class LeadSeries(Keys):
    def led(self, agent, card):
        reason = "Dev asks: " + agent
        found = run("1", "waiting", reason=reason, step=0)
        found.pipeline = {"name": "x", "steps": [{"id": "plan", "kind": "agent"}]}
        self.store.save(found)
        (self.store.files(found) / "lead.json").write_text(json.dumps({"question": reason, "answer": "", "rule": "", "suggest": "", "card": card}), encoding="utf-8")
        self.board.seen = None
        self.board.reload()
        self.board.press(ord("a"))

    def card_text(self):
        return " ".join(line.text.strip() for line in self.board.note(57))

    def answer(self, words):
        self.type_in(words)
        self.board.press(10)

    def test_a_typed_answer_under_a_turned_lead_ask_shows_the_agent_ask(self):
        asked = "Should the warehouse permanently persist historical transformation configuration definitions alongside downstream consumption documentation metadata?"
        turned = FIRST.replace("Store widgets in the existing table?", "Add a new table for widgets?")
        long = turned.replace("Only one table exists.", "w" * 300).replace("nothing else reads it.", "r" * 300)
        self.led(FIRST.replace("Store widgets in the existing table?", asked), long)
        self.assertIn(f"Your answer goes to: {asked}", self.card_text())
        self.type_in("yes")
        self.assertEqual(self.sent(), ("answer", "r/1","yes"))
        self.board.follow_up()
        self.assertIn(f"Kept with: {asked} yes", self.card_text())

    def test_each_card_of_a_series_shows_the_agent_ask_and_so_does_the_keep_offer(self):
        self.led(FIRST + SECOND, FIRST.replace("Store widgets in the existing table?", "Add a new table?") + SECOND.replace("Keep the old API?", "Remove the old API?"))
        self.assertIn("Your answer goes to: Store widgets in the existing table?", self.card_text())
        self.answer("yes")
        self.assertIn("Your answer goes to: Keep the old API?", self.card_text())
        self.type_in("yes")
        self.assertEqual(self.sent(), ("answer", "r/1","Store widgets in the existing table? yes\nKeep the old API? yes"))
        self.board.follow_up()
        self.assertIn("Store widgets in the existing table? yes Keep the old API? yes", self.card_text())

    def test_the_keep_offer_of_a_series_shows_long_agent_asks_and_answers_in_full(self):
        first = "Should the warehouse permanently persist historical transformation configuration definitions alongside downstream consumption documentation metadata?"
        second = "Should the scheduler permanently retain superseded orchestration configuration definitions alongside downstream consumption documentation metadata?"
        turned = FIRST.replace("Store widgets in the existing table?", "Add a new table?") + SECOND.replace("Keep the old API?", "Remove the old API?")
        self.led(FIRST.replace("Store widgets in the existing table?", first) + SECOND.replace("Keep the old API?", second), turned)
        self.answer("yes")
        self.type_in("yes")
        self.sent()
        self.board.follow_up()
        self.assertIn(f"{first} yes {second} yes", self.card_text())

    def test_a_long_answer_is_cut_on_the_keep_offer_and_kept_in_full(self):
        long = " ".join(["word"] * 30)
        self.led(FIRST, FIRST)
        self.type_in(long)
        self.assertEqual(self.sent(), ("answer", "r/1",long))
        self.board.follow_up()
        self.assertIn("word…", self.card_text())
        self.assertEqual(self.board.asking.options[0][2], long)

    def test_a_lead_ask_that_matches_adds_no_line(self):
        self.led(FIRST, FIRST)
        self.assertNotIn("Your answer goes to", self.card_text())

    def test_a_lead_card_never_changes_what_a_series_of_answers_sends(self):
        reason = "Dev asks: " + FIRST + SECOND
        sharp = FIRST.replace("Store widgets in the existing table?", "Drop the old tables too?") + SECOND.replace("Keep the old API?", "Break every client today?")
        found = run("1", "waiting", reason=reason, step=0)
        found.pipeline = {"name": "x", "steps": [{"id": "plan", "kind": "agent"}]}
        self.store.save(found)
        (self.store.files(found) / "lead.json").write_text(json.dumps({"question": reason, "answer": "", "rule": "", "suggest": "", "card": sharp}), encoding="utf-8")
        self.board.seen = None
        self.board.reload()
        self.board.press(ord("a"))
        self.assertEqual(self.board.asking.question, "1 of 2: Drop the old tables too?")
        self.board.press(10)
        self.assertEqual(self.sent(), ("answer", "r/1","Store widgets in the existing table? Use the existing table.\nKeep the old API? Keep it."))


if __name__ == "__main__":
    unittest.main()
