"""Nothing the Operator does to a stopped run answers a question its agent left open."""

import isolation  # noqa: F401
import json
import unittest

import test_early_reset
import test_lead_review_cap
from test_early_reset import ASK, SECOND
from workshop.engine_base import RETRY_AFTER


class EachActOnAStoppedRun(test_early_reset.EarlyReset):
    writes_notes = True
    turn, to_cap, at_cap = (getattr(test_lead_review_cap.Capped, name) for name in ("turn", "to_cap", "at_cap"))

    def retry(self):
        self.park_gone(self.start())
        return lambda: self.tick([])

    def fix(self):
        self.at_cap()
        return lambda: self.tick(["fix"])

    def resume_at_the_planned_reset(self):
        self.stop_on_second_cut()
        self.now = SECOND + RETRY_AFTER
        self.usage()
        return lambda: self.tick(["resume"])

    def resume_after_an_early_reset(self, status="idle"):
        self.stop_on_second_cut(status, act=["resume"])
        return lambda: self.beat(0, ["resume"])

    def resume_at_the_limit_menu(self):
        return self.resume_after_an_early_reset("blocked")

    def acts(self):
        return [e["type"] for e in self.engine.store.history() if e["type"] in ("lead_retried", "lead_acted", "retried")]

    def test_it_waits_while_the_question_is_open_and_goes_ahead_once_it_is_not(self):
        looks, rules = (self.retry, self.fix), (self.resume_at_the_planned_reset, self.resume_after_an_early_reset, self.resume_at_the_limit_menu)
        cases = [(stop, during) for stop in looks for during in (False, True)] + [(stop, False) for stop in rules]  # a rule makes no look
        for stop, during in cases:
            for name in ("ask.md", "protected-edit.md"):
                with self.subTest(act=stop.__name__, during=during, name=name):
                    self.setUp()
                    act, asked, reply = stop(), self.kept() / name, self.tools.claude
                    before, writes = self.acts(), during

                    def look(*args, **kwargs):
                        if writes:
                            asked.write_text(ASK, encoding="utf-8")
                        return reply(*args, **kwargs) | {"result": json.dumps({"retry": True, "note": "", "why": "It looks passing."})}

                    self.tools.claude = look
                    if not during:
                        asked.write_text(ASK, encoding="utf-8")
                    run = act()
                    self.assertEqual((run.stands, asked.exists() and asked.read_text(encoding="utf-8"), self.acts()), ("stop", ASK, before), run.reason)
                    writes = False
                    asked.unlink()
                    self.assertEqual(act().stands, "working", "the wait used the act up")


if __name__ == "__main__":
    unittest.main()
