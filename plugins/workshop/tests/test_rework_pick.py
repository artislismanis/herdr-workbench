"""A pick of the recommended option on the rework card is a yes, not a change to plan: features/own_rework.md."""

import isolation  # noqa: F401
import unittest

import test_engine_dropping as dropping
from workshop import stopcards
from workshop.features import asks
from workshop.pipeline import load

KEY = "reply-9"
REPORT = """## Decision
Ask: Build the fix?
Why now: The total is wrong.
Option 1: Build it. Right totals, one more round.
Option 2: Leave it. No work, wrong totals.
{fixes}
Recommendation: 1, as the test fails today.

VERDICT: REWORK
"""


class Picks(dropping.Case):
    def waits(self, fixes="Fixes: 1"):
        run = self.engine.start("r", KEY, self.root, "main", load("reply"), self.source, pr=dropping.PR, replying=True)
        files = self.engine.store.files(run)
        (files / "reply.md").write_text(REPORT.format(fixes=fixes), encoding="utf-8")
        (files / "replies.json").write_text("[]", encoding="utf-8")
        self.tools.statuses[run.agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual((run.status, run.current["id"]), ("waiting", "approve"), run.reason)
        return run

    def rows(self, run):
        (card,) = stopcards.cards(self.engine, run)
        return {label.split(".")[0]: (command, said) for label, command, said in card.options}

    def assert_built(self, run):
        self.assertEqual((run.status, run.current["id"]), ("running", "implement"), run.reason)

    def test_a_pick_of_the_recommended_option_is_a_yes(self):
        run = self.waits()
        rows = self.rows(run)
        self.assertEqual(rows["Build it"], ("approve", ""))
        self.assertEqual(rows["Leave it"][0], "send-to reply")
        self.assertEqual(rows["Start the rework"][0], "approve")
        self.assert_built(self.engine.approve(run))

    def test_decide_sends_the_yes(self):
        run = self.waits()
        sent = []
        self.engine.dispatch = lambda *args, still: sent.append(args) or 0
        cfg = {"repos": {"r": {"path": str(self.root)}}}
        found = next(one for one in asks.listing(self.engine, cfg) if one.ref == f"r/{KEY}")
        asks.decide(self.engine, cfg, str(found.number), "1")
        self.assertEqual(sent, [("approve", run.repo + "/" + run.key)])

    def test_typed_words_still_plan_again(self):
        run = self.waits()
        sent = []
        self.engine.dispatch = lambda *args, still: sent.append(args) or 0
        cfg = {"repos": {"r": {"path": str(self.root)}}}
        found = next(one for one in asks.listing(self.engine, cfg) if one.ref == f"r/{KEY}")
        asks.decide(self.engine, cfg, str(found.number), "Keep the old name.")
        self.assertEqual(sent, [("send-to", run.repo + "/" + run.key, "reply", "Keep the old name.")])

    def test_a_pick_that_fixes_does_not_list_is_planned_again(self):
        """The recommended option can be "do not build", so only a `Fixes:` line makes the pick a yes."""
        for fixes in ("", "Fixes: none", "Fixes: 2"):
            with self.subTest(fixes):
                self.setUp()
                rows = self.rows(self.waits(fixes=fixes))
                self.assertEqual(rows["Build it"][0], "send-to reply")
                self.assertEqual(rows["Start the rework"][0], "approve")

    def test_the_tasks_gate_keeps_what_its_rows_send(self):
        pipeline = {"name": "x", "steps": [{"id": "tasks", "kind": "agent", "prompt": "tasks.md"}, {"id": "approve", "kind": "gate", "report": "tasks", "then": {"REJECTED": {"goto": "tasks", "max": 2}}}]}
        run = self.stopped("8", status="waiting", step=1, reason="Accept the plan?")
        run.pipeline = pipeline
        (self.engine.store.files(run) / "tasks.md").write_text(REPORT.format(fixes="Fixes: 1"), encoding="utf-8")
        self.assertEqual(self.rows(run)["Build it"][0], "send-to tasks")


if __name__ == "__main__":
    unittest.main()
