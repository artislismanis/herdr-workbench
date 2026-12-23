import isolation  # noqa: F401
import unittest

from fakes import Case
from workshop.store import Run


class MergedPr(Case):
    """A run whose PR has merged is not held, even where workshop has yet to record the merge."""

    def test_a_run_whose_pr_merged_is_let_go(self):
        labelled = set()
        self.tools.changed_parts = lambda work, base, ref="HEAD": ["src/a.py"]  # what a run past implement built
        self.source.labels = lambda key: ["priority"] if key in labelled else []
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "FILES: src/a.py\nVERDICT: READY\n")
        self.engine.store.save(Run("repo", "DE-0", "/x", "main", {"name": "ticket", "steps": []}, files_planned=["src/a.py"], files_at=2000.0, begun=2000.0))
        labelled.add("DE-0")
        self.now += 61
        run = self.finish_agent(run, run.step_agent, "implement")
        self.assertEqual(run.waits_on, "DE-0")
        run.pr = "https://x/pull/1"
        self.tools.pr = {"state": "MERGED", "isDraft": False}
        self.now += 61
        self.assertEqual(self.engine.advance(run).waits_on, "")


if __name__ == "__main__":
    unittest.main()
