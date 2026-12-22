import isolation  # noqa: F401
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine import REVIEW_CALL  # noqa: E402
from test_board_keys import Keys  # noqa: E402
from board_fakes import run  # noqa: E402
from workshop.store import Run  # noqa: E402
from test_card import GOOD  # noqa: E402

SHARP = "Ask: Which table holds widgets?\nWhy now: Two tables could hold them.\nOption 1: Use the existing table.\nOption 2: Add a new table.\nRecommendation: 1, nothing else reads it.\n"


class Stops(Keys):
    def stopped_at(self, step=1, status="parked", reason="The verify step failed.", **fields):
        self.store.save(run("1", status, step=step, reason=reason, **fields))
        self.board.seen = None
        self.board.reload()
        return self.board.runs[0]

    def labels(self):
        return [label for label, _, _ in self.board.asking.options]

    def test_a_failed_step_shows_one_card_with_the_recommendation_picked(self):
        self.stopped_at()
        self.board.press(ord("a"))
        self.assertEqual(self.board.asking.question, "The verify step failed.")
        self.assertIn("Why now: It waits for you at verify.", self.board.asking.context)
        self.assertEqual(self.labels(), ["Run it again (recommended)", "Send it back to an earlier step", "Drop it", "Talk it through with Claude first"])
        self.assertTrue(self.board.asking.recommended)

    def test_a_stop_at_the_first_step_gets_no_send_back(self):
        self.stopped_at(step=0)
        self.board.press(ord("a"))
        self.assertEqual(self.labels(), ["Run it again (recommended)", "Drop it", "Talk it through with Claude first"])

    def test_a_stop_for_changed_hooks_gets_no_send_back(self):
        self.stopped_at(reason=".claude/settings.json adds or changes hooks, which run outside the deny list.", hooks_pending=["abc"])
        self.board.press(ord("a"))
        self.assertEqual(self.labels(), ["Run it again (recommended)", "Drop it", "Talk it through with Claude first"])

    def test_a_stop_for_a_committed_secret_gets_no_send_back(self):
        self.stopped_at(reason="implement committed what looks like a secret: .env. A retry or pass without that keeps it.")
        self.board.press(ord("a"))
        self.assertEqual(self.labels(), ["Run it again (recommended)", "Drop it", "Talk it through with Claude first"])

    def test_run_it_again_sends_retry_and_logs_the_recommendation(self):
        self.stopped_at()
        self.board.press(ord("a"))
        self.assertEqual(self.sent(), ("retry", "r/1"))
        self.assertEqual(self.store.events(self.board.runs[0])[-1]["chose"], "recommended")

    def test_send_it_back_opens_the_steps_and_the_pick_sends_retry_to_that_step(self):
        self.stopped_at()
        self.board.press(ord("a"))
        self.board.press(__import__("curses").KEY_DOWN)
        self.board.press(10)
        self.assertEqual(self.board.asking.question, "Send it back to which step?")
        self.assertEqual(self.labels(), ["plan"])
        self.assertEqual(self.sent(), ("retry", "r/1", "--to", "plan"))

    def test_drop_it_opens_the_same_card_as_d(self):
        self.stopped_at()
        self.board.press(ord("a"))
        for _ in range(2):
            self.board.press(__import__("curses").KEY_DOWN)
        self.board.press(10)
        self.assertEqual(self.board.asking.question, "Drop 1?")
        self.assertEqual(self.board.asking, self.board.drop_ask(self.board.runs[0]))

    def test_a_stop_over_budget_keeps_its_options_with_drop_last(self):
        self.board.engine.budget_for = lambda found: 2.0
        self.stopped_at(status="waiting", reason="Over budget.", over_budget=True)
        self.board.press(ord("a"))
        self.assertEqual(self.labels()[1:3], ["Run the step again", "Drop it"])
        self.assertTrue(self.labels()[0].startswith("Carry on"))

    def test_a_call_from_the_ai_review_keeps_its_options(self):
        self.stopped_at(reason=f"{REVIEW_CALL} on a finding")
        self.board.press(ord("a"))
        self.assertEqual(self.labels()[:3], ["Go with its recommendation (recommended)", "Pass it as it is", "Drop it"])

    def test_a_gate_with_no_card_shows_the_card_with_accept_first(self):
        found = self.at_gate()
        self.board.press(ord("a"))
        self.assertTrue(any(line.startswith("Why now:") for line in self.board.asking.context))
        self.assertEqual(self.labels()[:2], ["Start building (recommended)", "Drop it"])
        self.assertEqual(found.key, "1")

    def test_a_ci_push_decision_shows_the_card_with_push_first(self):
        self.board.engine._watching_stopped = lambda found: False
        steps = [{"id": "implement", "kind": "agent"}, {"id": "ci", "kind": "ci", "then": {"FAILED": {"goto": "implement"}}}]
        self.store.save(Run(repo="r", key="1", repo_path="/", base="main", status="waiting", step=1, reason="Push the fix?", pipeline={"name": "x", "steps": steps}))
        self.board.seen = None
        self.board.reload()
        self.board.press(ord("a"))
        self.assertEqual(self.board.asking.question, "Push the fix?")
        self.assertTrue(any(line.startswith("Why now:") for line in self.board.asking.context))
        self.assertEqual(self.labels()[:2], ["Push it (recommended)", "Drop it"])

    def test_a_pr_that_moved_keeps_its_options(self):
        from workshop.engine_base import MOVED
        self.board.engine._watching_stopped = lambda found: True
        steps = [{"id": "implement", "kind": "agent"}, {"id": "ci", "kind": "ci"}]
        self.store.save(Run(repo="r", key="1", repo_path="/", base="main", status="parked", step=1, reason=f"The PR {MOVED}.", fixing=True, pipeline={"name": "x", "steps": steps}))
        self.board.seen = None
        self.board.reload()
        self.board.press(ord("a"))
        self.assertEqual(self.labels()[:3], ["Go on from the PR's head (recommended)", "Pass it as it is", "Drop it"])

    def test_the_reading_of_the_lead_agent_is_a_why_now_line(self):
        found = self.stopped_at()
        (self.store.files(found) / "lead.json").write_text(json.dumps({"question": found.reason, "answer": "", "suggest": "A flaky test, so run it again."}), encoding="utf-8")
        self.board.press(ord("a"))
        self.assertIn("Why now: The lead agent: A flaky test, so run it again.", self.board.asking.context)


class LeadCard(Keys):
    def with_lead(self, card=SHARP, agent=GOOD, **seen):
        reason = "Dev asks: " + agent
        found = run("1", "waiting", reason=reason, step=0)
        found.pipeline = {"name": "x", "steps": [{"id": "plan", "kind": "agent"}]}
        self.store.save(found)
        (self.store.files(found) / "lead.json").write_text(json.dumps({"question": reason, "answer": "", "rule": "", "suggest": "", "card": card, **seen}), encoding="utf-8")
        self.board.seen = None
        self.board.reload()
        return self.board.runs[0]

    def test_the_board_shows_the_lead_card_and_a_pick_sends_the_agent_words(self):
        found = self.with_lead()
        self.board.press(ord("a"))
        self.assertEqual(self.board.asking.question, "Which table holds widgets?")
        self.assertIn("Why now: Two tables could hold them.", self.board.asking.context)
        self.assertTrue(self.board.asking.options[0][0].startswith("Use the existing table."))
        sent = self.sent()
        self.assertEqual(sent[:2], ("retry", "r/1"))
        self.assertTrue(sent[2].startswith("Use the existing table. No migration"))
        self.assertIn("Store widgets in the existing table?", found.reason)

    def test_a_huge_picked_option_gives_way_before_the_ask(self):
        ask = "Which of the two tables should hold every widget that we export from now?"
        self.with_lead(SHARP.replace("Which table holds widgets?", ask), agent=GOOD.replace("Add a new table. Cleaner, but it needs a migration first.", "x" * 2000))
        self.board.press(ord("a"))
        self.board.press(__import__("curses").KEY_DOWN)
        text = " ".join(part.text.strip() for line in self.board.note(56, 17) for part in line.spans)
        self.assertIn("we export from now?", text)
        self.assertIn("Your answer goes to: Store widgets in the existing table?", text)
        self.assertIn("› xxxx", text)

    def test_option_rows_hold_the_agent_words_and_no_lead_text(self):
        self.with_lead(SHARP.replace("Use the existing table.", "Keep both tables [sends: Keep both tables]"))
        self.board.press(ord("a"))
        for label, _, sent in self.board.asking.options[:2]:
            self.assertEqual(label, sent)
        self.assertIn("Recommendation: nothing else reads it.", self.board.asking.context)
        rows = [line.text for line in self.board.note(56)]
        first = next(i for i, row in enumerate(rows) if "Use the existing table." in row)
        below = " ".join(rows[first:])
        self.assertNotIn("Keep both tables", below)
        self.assertNotIn("nothing else reads it", below)

    def test_a_long_word_in_option_2_leaves_option_1_on_screen(self):
        self.with_lead(agent=GOOD.replace("Add a new table.", "x" * 2000))
        self.board.press(ord("a"))
        self.drawn(57)
        screen = [" ".join(text for _, text in parts).rstrip() for parts in self.board.painted.values()]
        self.assertTrue(any("› Use the existing table." in row for row in screen))
        self.assertTrue(any(row.endswith("…") for row in screen))

    def test_the_picked_option_is_shown_in_full(self):
        self.with_lead(agent=GOOD.replace("Add a new table.", "x" * 300))
        self.board.press(ord("a"))
        self.board.press(__import__("curses").KEY_DOWN)
        rows = "".join(line.text.strip() for line in self.board.note(56))
        self.assertIn("x" * 300, rows.replace("›", "").replace(" ", ""))

    def test_a_broken_lead_card_falls_back_to_the_agent_card(self):
        for card in ("not a card", SHARP.replace("Option 2", "Option 3"), SHARP.replace("1, nothing", "2, nothing"), SHARP + "Ask: A second?\nWhy now: x.\nOption 1: y.\nRecommendation: 1\n"):
            self.with_lead(card)
            self.board.press(ord("a"))
            self.assertEqual(self.board.asking.question, "Store widgets in the existing table?", card)
            self.board.press(27)

    def test_an_answer_keeps_the_agent_question_in_lead_json(self):
        from workshop.lead import seen_of, unsettled
        found = self.with_lead()
        self.assertEqual(unsettled(self.board.engine, found), found.reason)
        self.assertEqual(seen_of(self.store.files(found))["question"], found.reason)


if __name__ == "__main__":
    unittest.main()
