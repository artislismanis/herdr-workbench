"""A run held at a restack step that has already run doesn't end the tick."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_engine_steps as steps  # noqa: E402  a module, so its tests don't run again here
from fakes import to_draft  # noqa: E402
from workshop import tick  # noqa: E402
from workshop.store import Run  # noqa: E402

SENT_BACK = """## Findings

### F1 blocking: the edge is missed

Reached by: any run.
Costs: the result.
Caused by: src/a.py:1

VERDICT: CHANGES_NEEDED
"""


class HeldAfterRestack(unittest.TestCase):
    def test_the_tick_goes_on_where_a_rework_round_waits_at_a_done_restack(self):
        case = steps.PriorityHolds("test_a_priority_run_builds_past_an_earlier_one")
        self.addCleanup(case.doCleanups)
        case.setUp()
        engine, tools = case.engine, case.tools
        engine.store.save(Run(repo="repo", key="DE-0", repo_path=str(case.root), base="main", pipeline=to_draft(), branch="workshop/de-0", status="done"))
        run = engine.start("repo", "DE-1", case.root, "workshop/de-0", to_draft(), case.source, below="DE-0")
        run = case.finish_agent(run, "ws-fd420d-de-1", "tasks", "FILES: src/a.py\nVERDICT: READY\n")
        tools.tips, tools.ancestor, tools.conflict = {"workshop/de-0": "new"}, False, True
        run = case.built(run)  # the PR below moved while the builder worked
        self.assertEqual(run.current["id"], "restack")
        tools.conflict, tools.ancestor = False, True
        run = case.finish_agent(run, run.step_agent, "restack", "VERDICT: DONE\n")
        self.assertEqual(run.current["id"], "ai-review")
        run = case.finish_agent(run, run.step_agent, "ai-review", SENT_BACK)
        self.assertEqual(run.current["id"], "implement")
        case.other("DE-9")
        case.labelled.add("DE-9")
        run = case.built(run)  # a priority run took the same file while the builder reworked
        self.assertEqual((run.current["id"], run.waits_on), ("restack", "DE-9"))
        tick.restack_all(engine)
        self.assertEqual(engine.store.load("repo", "DE-1").waits_on, "DE-9")


if __name__ == "__main__":
    unittest.main()
