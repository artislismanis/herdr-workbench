"""A read-only step stopped for a half report leaves no edits of its own behind."""

import isolation  # noqa: F401
import unittest

import test_lead_act_done
from fakes import to_draft


class CutOffStopPutsReadOnlyEditsBack(test_lead_act_done.Limited):
    def test_a_stray_edit_is_put_back_at_the_stop(self):
        pipeline = to_draft()
        next(step for step in pipeline["steps"] if step["id"] == "build")["read_only"] = True
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual(run.current["id"], "build", run.reason)
        (self.kept() / "build.md").write_text("## What changed\n\nHalf of it.\n", encoding="utf-8")
        self.tools.changed = [" M stray.py"]
        self.transcript()
        self.idle(run)
        run = self.engine.advance(run)
        self.assertEqual(run.current["id"], "build", run.reason)
        self.assertEqual(self.tools.changed, [], run.reason)


if __name__ == "__main__":
    unittest.main()
