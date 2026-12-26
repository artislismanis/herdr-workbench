"""A file a person adds at a stop is still there after they resume into a wait at the limit menu."""

import isolation  # noqa: F401
import unittest

import test_lead_act_done

MONDAY = 3 * 86400.0


class MenuWaitAfterAResume(test_lead_act_done.Limited):
    def resumed_with_a_new_file(self, half):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "build", "Done.\n")
        if half:
            del run.current["verdict"]
            self.engine.save(run)
        self.transcript(weekly=self.now + MONDAY)
        self.tools.statuses[run.step_agent] = "blocked"
        run = self.engine.advance(run)  # the first wait
        self.now = run.resumes_at + 1
        run = self.engine.advance(run)  # a new session takes over
        if half:
            (self.kept() / "ai-review.md").write_text("Half of it.\n", encoding="utf-8")
        self.now += 60
        self.transcript(weekly=self.now + MONDAY)  # which the limit cuts off too
        self.tools.statuses[run.step_agent] = "blocked"
        run = self.engine.advance(run)
        self.now += MONDAY + 3600
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.current["id"]), ("stop", "ai-review"), run.reason)
        self.tools.changed = [*self.tools.changed, "?? mine.txt"]
        run = self.engine.resume(run, person=True)
        if run.resumes_at:
            self.now = max(self.now, run.resumes_at) + 1
            run = self.engine.advance(run)
        self.assertIn("?? mine.txt", self.tools.changed, f"mine.txt was deleted: {run.stands} {run.reason}")

    def test_a_file_added_at_the_stop_is_kept(self):
        self.resumed_with_a_new_file(half=False)

    def test_it_is_kept_where_the_report_is_half_written(self):
        self.resumed_with_a_new_file(half=True)


if __name__ == "__main__":
    unittest.main()
