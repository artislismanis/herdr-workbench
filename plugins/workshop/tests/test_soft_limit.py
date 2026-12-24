"""A step past its soft limit has its agent told to finish, once, and nothing else changes."""
import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import events  # noqa: E402
from workshop.features import otel  # noqa: E402
from workshop.pipeline import PipelineError, expand, validate  # noqa: E402
from workshop.stats import stats, stats_data  # noqa: E402
from workshop.store import Run  # noqa: E402
from workshop.tools import Tools  # noqa: E402
from fakes import Case  # noqa: E402

AGENT = "ws-fd420d-de-1"


class SoftLimit(Case):
    def begin(self, **settings):
        self.engine.stall_minutes = self.engine.quiet_minutes = 999
        run = self.start()
        run.pipeline["steps"][0].update(settings)
        return self.engine.advance(run)  # the first look starts the clock

    def after(self, run, minutes):
        self.now += minutes * 60
        return self.engine.advance(run)

    def events(self, run):
        return [e for e in self.engine.store.events(run) if e["type"] == "soft_limit"]

    def sent(self):
        return [text for _, text in self.tools.told]

    def test_the_default_limit_is_30_minutes(self):
        run = self.after(self.begin(), 29)
        self.assertEqual(self.sent(), [])
        run = self.after(run, 1)
        (text,) = self.sent()
        for part in ("Finish what the ticket needs", "Name what is left in your report", "end your turn", "verdict line included", "tasks.md"):
            self.assertIn(part, text)
        self.assertEqual((run.status, self.tools.nudges), ("running", []))
        self.assertEqual([(e["step"], e["minutes"]) for e in self.events(run)], [("tasks", 30)])

    def test_its_step_and_minutes_go_to_the_telemetry_store(self):
        run = self.after(self.begin(), 30)
        sent = otel.record(self.events(run)[0], events.table(), 0)["attributes"]
        found = {one["key"]: one["value"] for one in sent}
        self.assertEqual((found["step"], found["minutes"]), ({"stringValue": "tasks"}, {"intValue": "30"}))

    def test_a_step_can_set_its_own(self):
        run = self.after(self.begin(soft_minutes=10), 9)
        self.assertEqual(self.sent(), [])
        self.after(run, 1)
        self.assertEqual(len(self.sent()), 1)

    def test_it_is_said_once_even_after_a_restart(self):
        run = self.after(self.after(self.begin(), 30), 1)
        self.engine = self.fresh_engine()
        self.engine.stall_minutes = self.engine.quiet_minutes = 999
        run = self.after(self.engine.store.load(run.repo, run.key), 1)
        self.assertEqual((len(self.sent()), len(self.events(run))), (1, 1))

    def test_a_retry_after_a_stop_can_say_it_again(self):
        run = self.after(self.begin(), 30)
        self.engine._park(run, "stopped", "broken")
        self.engine.save(run)
        self.now += 40 * 60
        run = self.after(self.engine.retry(run, "again"), 0)
        run = self.after(self.after(run, 0), 29)
        said = lambda: len(self.sent()) + sum("soft limit" in line for line in self.tools.lines)
        self.assertEqual(said(), 1)
        self.after(run, 1)
        self.assertEqual(said(), 2)

    def test_a_blocked_or_gone_agent_is_not_told(self):
        for status in ("blocked", "gone", "unknown"):
            with self.subTest(status):
                self.setUp()
                run = self.begin()
                run.ruled["tasks:agent gone"] = 99  # no restart, which gives it a working agent again
                self.tools.statuses[AGENT] = status
                self.after(run, 31)
                self.assertEqual((self.sent(), [line for line in self.tools.lines if "soft limit" in line]), ([], []))

    def test_a_step_that_has_reported_is_not_told(self):
        run = self.begin()
        (self.kept() / "tasks.md").write_text("VERDICT: READY\n", encoding="utf-8")
        self.after(run, 31)
        self.assertEqual(self.sent(), [])

    def test_a_step_that_has_asked_a_question_is_not_told(self):
        run = self.begin()
        self.engine._ask_file(run).write_text("Ask: which one?\n", encoding="utf-8")
        self.after(run, 31)
        self.assertEqual(self.sent(), [])

    def test_a_step_that_has_asked_for_a_protected_edit_is_not_told(self):
        run = self.begin()
        self.engine._edit_file(run).write_text("- `.mcp.json`: the step needs it\n", encoding="utf-8")
        self.after(run, 31)
        self.assertEqual(self.sent(), [])

    def test_a_talk_is_not_told(self):
        self.after(self.begin(interactive=True), 31)
        self.assertEqual(self.sent(), [])

    def test_a_soft_limit_at_the_hard_limit_sends_nothing(self):
        self.after(self.begin(minutes=20, soft_minutes=20), 20)
        self.assertEqual(self.sent(), [])

    def test_the_hard_limit_still_stops_the_step(self):
        run = self.after(self.begin(), 30)
        run = self.after(run, 16)
        self.assertEqual(run.status, "parked")
        self.assertIn("ran past its time limit", run.reason)

    def test_a_usage_limit_wait_does_not_count(self):
        run = self.after(self.begin(), 20)
        self.tools.resets, self.tools.statuses[AGENT] = self.now + 3600, "idle"
        run = self.after(run, 0)
        self.assertTrue(run.resumes_at)
        self.tools.resets = 0
        run = self.after(run, 120)  # told to carry on
        run = self.after(run, 0)
        run = self.after(run, 9)
        self.assertEqual(self.sent(), [])
        self.after(run, 1)
        self.assertEqual(len(self.sent()), 1)

    def test_a_wait_ended_by_typing_in_the_pane_does_not_count(self):
        run = self.after(self.begin(), 20)
        self.tools.resets, self.tools.statuses[AGENT] = self.now + 3600, "idle"
        run = self.after(run, 0)
        self.tools.resets, self.tools.statuses[AGENT] = 0, "working"
        run = self.after(run, 15)
        run = self.after(run, 9)
        self.assertEqual(self.sent(), [])
        self.after(run, 1)
        self.assertEqual(len(self.sent()), 1)

    def test_an_agent_waiting_on_its_background_work_is_told(self):
        run = self.begin()
        self.tools.statuses[AGENT], self.tools.pending = "idle", {"job"}
        run = self.after(run, 30)
        self.assertEqual((self.sent(), sum("soft limit" in line for line in self.tools.lines)), ([], 1))
        self.assertEqual(len(self.events(run)), 1)

    def test_a_message_that_fails_to_send_is_logged_and_sent_later(self):
        run = self.begin()
        self.tools.prompt_fails = "herdr agent failed"
        run = self.after(run, 30)
        self.assertEqual((run.status, self.events(run)), ("running", []))
        self.assertIn("soft limit message: herdr agent failed", [e.get("reason") for e in self.engine.store.events(run)])
        self.tools.prompt_fails = ""
        self.after(run, 1)
        self.assertEqual(len(self.sent()), 1)

    def test_state_saved_without_the_fields_loads(self):
        old = {k: v for k, v in vars(self.start()).items() if not k.startswith("soft_")}
        self.assertEqual((Run(**old).soft_told, Run(**old).soft_spent, Run(**old).soft_seen), (False, 0.0, 0.0))

    def test_stats_counts_the_messages_by_step(self):
        run = self.after(self.begin(), 30)
        history = self.engine.store.history()
        self.assertEqual(stats_data(history, {})["soft_limit_by_step"], {"tasks": 1})
        self.assertIn("Told to finish at the soft limit, by step:\n  tasks: 1", stats(history, {}))


class Telling(unittest.TestCase):
    def test_a_working_agent_gets_the_line_with_no_key_and_no_wait(self):
        with mock.patch("workshop.tools.run") as run:
            Tools.tell(None, "a", "finish")
        run.assert_called_once_with("herdr", "agent", "prompt", "a", "finish")


class Setting(unittest.TestCase):
    def check(self, step, table):
        return validate(expand({"steps": [step], "step": {step: table}}, "p"))

    def test_an_agent_step_takes_it(self):
        self.assertEqual(self.check("implement", {"soft_minutes": 5})["steps"][0]["soft_minutes"], 5)

    def test_a_bad_value_is_refused(self):
        for value in (0, -1, 1.5, "30", True):
            with self.subTest(value), self.assertRaisesRegex(PipelineError, "soft_minutes must be 1 or more"):
                self.check("implement", {"soft_minutes": value})

    def test_a_step_with_no_agent_refuses_it(self):
        for step in ("qa", "ci", "proof"):
            with self.subTest(step), self.assertRaisesRegex(PipelineError, "takes only"):
                self.check(step, {"soft_minutes": 5})


if __name__ == "__main__":
    unittest.main()
