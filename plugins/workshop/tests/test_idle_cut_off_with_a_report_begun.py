"""An idle builder the limit cut off waits, though it has begun its report."""

import isolation  # noqa: F401
import unittest

import test_lead_act_done


class IdleCutOffWithAReportBegun(test_lead_act_done.Limited):
    def test_a_build_cut_off_with_half_a_report_is_not_done(self):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual(run.current["id"], "build", run.reason)
        (self.kept() / "build.md").write_text("## What changed\n\nHalf of it.\n", encoding="utf-8")
        self.transcript(weekly=self.now + 3 * 86400)
        self.idle(run)
        run = self.engine.advance(run)
        self.assertEqual((run.current["id"], run.resumes_at > self.now), ("build", True), run.reason)


if __name__ == "__main__":
    unittest.main()
