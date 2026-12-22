import isolation  # noqa: F401
import os
import unittest
from unittest import mock

from fakes import Case
from workshop.pipeline import expand, validate


class LaterRound(Case):
    def setUp(self):
        super().setUp()
        none = str(self.root / "none")  # the shipped pipelines, not yours
        env = mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": none, "WORKSHOP_REPOS": none, "WORKSHOP_PROMPTS": none})
        env.start()
        self.addCleanup(env.stop)

    def test_every_ai_review_round_keeps_high_effort_and_says_nothing_on_mutation_tests(self):
        pipeline = validate(expand({"steps": ["implement", "ai-review"]}, "mine"))
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        for verdict in ("CHANGES_NEEDED", "PASS"):
            run = self.finish_agent(run, run.step_agent, "implement")
            self.assertEqual(self.tools.efforts[run.step_agent], "high")
            self.assertNotIn("mutation", self.tools.prompts[-1][1].lower())
            run = self.finish_agent(run, run.step_agent, "ai-review", f"VERDICT: {verdict}\n")


if __name__ == "__main__":
    unittest.main()
