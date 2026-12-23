import isolation  # noqa: F401
import unittest

from fakes import Case
from workshop.shell import ToolError
from workshop.store import Run


class NotStarted(Case):
    """A step whose agent was never prompted waits for a priority run, whatever delayed it."""

    def setUp(self):
        super().setUp()
        self.labelled = set()
        self.tools.changed_parts = lambda work, base, ref="HEAD": ["src/a.py"]  # what a run past implement built
        self.source.labels = lambda key: ["priority"] if key in self.labelled else []

    def building(self):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "FILES: src/a.py\nVERDICT: READY\n")
        self.assertEqual((run.current["id"], run.phase), ("implement", "prompted"))
        return run

    def built(self, run):
        self.now += 61
        return self.finish_agent(run, run.step_agent, "implement")

    def arrives(self, run):
        """A priority run that shares the file turns up, and the tick looks again."""
        self.engine.store.save(Run("repo", "DE-0", "/x", "main", {"name": "ticket", "steps": []}, files_planned=["src/a.py"], files_at=2000.0, begun=2000.0))
        self.labelled.add("DE-0")
        self.now += 61
        return self.engine.advance(self.engine.store.load("repo", "DE-1"))  # a tick reads each run afresh

    def test_a_step_the_usage_limits_held_waits_for_a_priority_run(self):
        run = self.building()
        self.throttle.held = "5h usage is 90%, above 85%."
        run = self.built(run)
        self.assertEqual(run.phase, "")
        self.throttle.held = ""
        self.assertEqual(self.arrives(run).waits_on, "DE-0")

    def test_a_step_whose_prompt_failed_waits_for_a_priority_run(self):
        run = self.building()
        real = self.engine._prompt_agent

        def failed(*args, **kwargs):
            raise ToolError("no pane")

        self.engine._prompt_agent = failed
        run = self.built(run)
        self.assertEqual((run.status, run.phase), ("parked", ""))
        self.engine._prompt_agent = real
        self.arrives(run)
        self.assertEqual(self.engine.retry(self.engine.store.load("repo", "DE-1")).waits_on, "DE-0")


if __name__ == "__main__":
    unittest.main()
