import isolation  # noqa: F401
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_trial_prompt as prompts  # noqa: E402
from fakes import Case  # noqa: E402


class LaterGaps(Case):
    writes_notes = True
    rate, to_review, fixed, review = prompts.Running.rate, prompts.Running.to_review, prompts.Running.fixed, prompts.Running.review

    def setUp(self):
        super().setUp()
        none = str(self.root / "none")
        env = mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": none, "WORKSHOP_REPOS": none, "WORKSHOP_PROMPTS": none})
        env.start()
        self.addCleanup(env.stop)

    def test_an_open_fault_the_light_rule_turns_into_a_note_is_a_known_gap(self):
        run = self.to_review("trial", prompts.reviewed({**prompts.TRIAL, "later": True}))
        run = self.review(run, ("F1", "blocking", "it breaks"))  # the full prompt, before the draw
        with prompts.drawing("trial"):
            run = self.fixed(run)
        # The same fault, still there, with none of the lines the light prompt asks for.
        run = self.finish_agent(run, run.step_agent, "ai-review", "## Findings\n\n### F1 blocking: it breaks\n\nfile.py:1\n\nVERDICT: PASS\n")
        self.assertEqual(self.engine._gaps(run), ["- it breaks"])


if __name__ == "__main__":
    unittest.main()
