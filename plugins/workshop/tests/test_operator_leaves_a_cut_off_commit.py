"""An Operator's retry doesn't get a read-only step past a commit it made before a cut-off."""

import isolation  # noqa: F401
import json
import unittest

import test_lead_act_done
from fakes import to_draft


class OperatorLeavesACutOffCommit(test_lead_act_done.Limited):
    def test_the_commit_still_holds_the_run_after_the_operator_has_looked(self):
        pipeline = to_draft()
        next(step for step in pipeline["steps"] if step["id"] == "build")["read_only"] = True
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual(run.current["id"], "build", run.reason)
        (self.kept() / "build.md").write_text("## What changed\n\nHalf of it.\n", encoding="utf-8")
        self.tools.heads[0] = "c0mm1t"
        self.transcript()
        self.idle(run)
        run = self.engine.advance(run)
        self.assertEqual(run.stands, "stop", run.reason)
        self.assertIn("is read-only but changed files.", run.reason)
        self.tools.replies = [json.dumps({"retry": True, "note": "", "why": "The usage limit cut it off, so I'd run it again."})]
        run = self.tick(None)
        if run.stands == "working":  # it was run again, so let that agent end cleanly
            for path in self.folder.glob("*.jsonl"):
                path.unlink()
            run = self.finish_agent(run, run.step_agent or run.agent, "build", "Done.\n")
        self.assertEqual((run.current["id"], run.stands), ("build", "stop"), run.reason)


if __name__ == "__main__":
    unittest.main()
