"""A wait that ends before any new reply still knows the limit cut the step off."""

import isolation  # noqa: F401
import json
import os
import time
import unittest

import test_lead_act_done
from workshop import transcripts


class EndedWaitKeepsTheCutOff(test_lead_act_done.Limited):
    def writes(self, *lines):
        """Adds lines to the agent's transcript now, with the file's time on the test's clock."""
        path = self.folder / "s.jsonl"
        stamp = {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.now))}
        with path.open("a", encoding="utf-8") as out:
            out.writelines(json.dumps(line | stamp) + "\n" for line in lines)
        os.utime(path, (self.now, self.now))

    def refused(self, resets):
        reply = {"type": "assistant", "error": "rate_limit", "isApiErrorMessage": True, "apiError": transcripts.USAGE_LIMIT, "apiErrorParams": {"rate_limit_info": {"rateLimitType": "seven_day", "resetsAt": resets}}, "message": {"id": "m", "content": [{"type": "text", "text": "Limit."}]}}
        return reply, {"type": "system", "subtype": "informational", "content": transcripts.REACHED}

    def test_one_of_two_background_tasks_ends_during_the_wait(self):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual(run.current["id"], "build", run.reason)
        report = self.kept() / "build.md"
        report.write_text("## What changed\n\nHalf of it.\n", encoding="utf-8")
        os.utime(report, (self.now, self.now))  # or it reads as written after every look, on the test's clock
        reset = self.now + 3 * 86400
        self.now += 5
        self.writes(*({"type": "user", "toolUseResult": {"backgroundTaskId": task}} for task in ("suite", "server")), *self.refused(reset))
        self.now += 60
        self.idle(run)
        run = self.engine.advance(run)
        self.assertGreater(run.resumes_at, self.now, run.reason)
        self.now += 600
        self.writes({"type": "user", "origin": {"kind": "task-notification"}, "message": {"content": "<task-notification><task-id>suite</task-id></task-notification>"}}, *self.refused(reset))
        for _ in range(2):
            self.now += 30
            run = self.engine.advance(run)
        self.assertEqual(run.current["id"], "build", run.reason)


if __name__ == "__main__":
    unittest.main()
