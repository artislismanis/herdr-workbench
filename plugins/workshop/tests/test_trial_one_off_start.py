import isolation  # noqa: F401
import unittest

import test_trial
from workshop.features import trial
from workshop.tools import ToolError


class OneOff(unittest.TestCase):
    def test_one_failed_start_does_not_take_a_run_off_its_trial(self):
        case = test_trial.Running("test_a_restart_draws_again")
        case.setUp()
        self.addCleanup(case.doCleanups)
        real, failed = case.tools.start_agent, []

        def start(name, pane, files, model="", *args, **kwargs):
            if model == "sonnet" and "ai-review" in name and not failed:
                failed.append(name)
                case.tools.statuses[name] = "blocked"
                raise ToolError("herdr agent failed: agent_not_ready")
            real(name, pane, files, model, *args, **kwargs)

        case.tools.start_agent = start
        run = case.to_review("trial")
        starts = sum(row["failed_starts"] for row in trial.rows(case.engine.store.history()))
        self.assertEqual((run.status, run.arms["ai-review"]["arm"], case.tools.models[run.step_agent], starts), ("running", "trial", "sonnet", 0))


if __name__ == "__main__":
    unittest.main()
