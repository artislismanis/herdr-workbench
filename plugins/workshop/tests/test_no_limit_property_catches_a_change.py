"""The property test of a run with no limit must fail where such a run goes another way."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_early_reset
from workshop.engine_steps import Steps


class NoLimitPropertyCatchesAChange(unittest.TestCase):
    def test_it_fails_where_a_run_with_no_limit_now_waits_for_ever_with_no_report(self):
        today = Steps._waits_for_limit

        def changed(engine, run, step, agent, *args, **kwargs):
            return today(engine, run, step, agent, *args, **kwargs) or not engine._report(run, step).exists()

        result = unittest.TestResult()
        with mock.patch.object(Steps, "_waits_for_limit", changed):
            test_early_reset.Properties("test_a_run_with_no_limit_in_its_transcript_goes_as_it_did_before").run(result)
        self.assertFalse(result.wasSuccessful(), "the property test passed though a run with no limit went another way")


if __name__ == "__main__":
    unittest.main()
