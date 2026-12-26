"""A question the agent writes while the Operator looks at its stop stays open for the person."""

import isolation  # noqa: F401
import json
import unittest

import test_lead_act_done

ASK = "Ask: May I drop the table?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n"


class QuestionWrittenDuringTheLook(test_lead_act_done.Limited):
    def test_a_retry_from_that_look_does_not_answer_it(self):
        for name in ("ask.md", "protected-edit.md"):
            with self.subTest(name=name):
                self.setUp()
                run = self.start()
                agent, ask, reply = run.step_agent or run.agent, self.kept() / name, self.tools.claude
                self.tools.statuses[agent] = "working"
                self.engine.advance(run)
                self.now += 50 * 60
                run = self.engine.advance(self.engine.store.find("DE-1"))
                self.assertIn("ran past its time limit", run.reason)

                def look(*args, **kwargs):
                    ask.write_text(ASK, encoding="utf-8")
                    self.tools.statuses[agent] = "idle"
                    return reply(*args, **kwargs)

                self.tools.claude = look
                self.tools.replies = [json.dumps({"retry": True, "note": "Carry on.", "why": "It looks passing."})]
                run = self.tick([])
                self.assertEqual(len(self.tools.asked), 1)
                self.assertEqual((run.stands, ask.exists()), ("stop", True), "the Operator answered the open question itself")


if __name__ == "__main__":
    unittest.main()
