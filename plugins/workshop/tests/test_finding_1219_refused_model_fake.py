import isolation  # noqa: F401
import unittest

import test_trial_prompt

CASE = "test_it_doesnt_move_a_prompt_alone_to_the_main_arm"


class RefusedModelFake(unittest.TestCase):
    def test_the_refused_model_case_stops_with_no_restart(self):
        case = test_trial_prompt.ModelRefused(CASE)
        case.setUp()
        self.addCleanup(case.doCleanups)
        getattr(case, CASE)()
        self.assertEqual([e for e in case.engine.store.history() if e["type"] == "rule_retried"], [])


if __name__ == "__main__":
    unittest.main()
