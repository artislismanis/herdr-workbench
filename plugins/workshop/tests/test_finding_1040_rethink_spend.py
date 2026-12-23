"""A rethink must count what the build it cuts off had spent."""

import isolation  # noqa: F401
import unittest

from fakes import Case


class Finding(Case):
    def test_rethink_logs_the_spend_of_the_build_it_cuts_off(self):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.tools.statuses[run.step_agent] = "working"
        run = self.engine.advance(run)
        self.now += 60
        self.engine.rethink(run)
        spent = [e["step"] for e in self.engine.store.events(run) if e["type"] == "spent"]
        self.assertIn("implement", spent)


if __name__ == "__main__":
    unittest.main()
