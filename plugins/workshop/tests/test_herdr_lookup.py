import isolation  # noqa: F401
import dataclasses
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import shell, tools  # noqa: E402
from workshop.shell import Unanswered  # noqa: E402
from workshop.tools import Tools  # noqa: E402
from fakes import Case  # noqa: E402

NOT_FOUND = '{"error":{"code":"agent_not_found","message":"agent target x not found"},"id":"cli:agent:get"}'
NO_SERVER = '{"error":{"code":"server_not_running","message":"no server"},"id":"cli:agent:get"}'
LIVE = json.dumps({"result": {"agent": {"agent_status": "working"}}})


def answer(code=0, out="", err=""):
    return subprocess.CompletedProcess([], code, out, err)


class Lookup(unittest.TestCase):
    def ask(self, *answers):
        with mock.patch.object(tools, "herdr_run", side_effect=list(answers)) as herdr, mock.patch.object(tools.time, "sleep"):
            try:
                return Tools().agent_status("x"), herdr.call_count
            except Unanswered as no_answer:
                return no_answer, herdr.call_count

    def test_herdrs_own_no_such_agent_is_gone(self):
        self.assertEqual(self.ask(answer(1, "", NOT_FOUND)), ("gone", 1))

    def test_a_status_passes_through(self):
        self.assertEqual(self.ask(answer(0, LIVE)), ("working", 1))

    def test_a_failure_then_an_answer_is_the_answer(self):
        for failed in (answer(1, "", NO_SERVER), answer(1, "", "boom"), answer(0, "not json"), answer(0, "{}"), subprocess.TimeoutExpired("herdr", 10)):
            with self.subTest(failed=failed):
                self.assertEqual(self.ask(failed, answer(0, LIVE)), ("working", 2))

    def test_a_failure_that_lasts_is_no_answer_and_not_a_death(self):
        for failed in (answer(1, "", NO_SERVER), answer(1, "", ""), answer(0, "not json"), subprocess.TimeoutExpired("herdr", 10)):
            with self.subTest(failed=failed):
                got, calls = self.ask(*[failed] * tools.LOOKUP_TRIES)
                self.assertIsInstance(got, Unanswered)
                self.assertEqual(calls, tools.LOOKUP_TRIES)


class Pinned(unittest.TestCase):
    """Whatever the caller's environment says, herdr is asked on the server the runs live on."""

    def setUp(self):
        patch = mock.patch.dict(os.environ, {"HERDR_SOCKET_PATH": "/tmp/foreign.sock"})
        patch.start()
        self.addCleanup(patch.stop)
        self.pin = shell.herdr_socket()

    def test_it_is_the_default_servers_socket_not_the_callers(self):
        self.assertEqual(self.pin, str(Path.home() / ".config/herdr/herdr.sock"))

    def test_a_lookup_and_a_pane_call_run_with_it(self):
        with mock.patch.object(shell.subprocess, "run", return_value=answer(0, LIVE)) as ran:
            Tools().agent_status("x")
            Tools().pane_alive("p1")
            Tools().close_pane("p1")
        self.assertEqual(len(ran.call_args_list), 3)
        for call in ran.call_args_list:
            self.assertEqual(call.kwargs["env"]["HERDR_SOCKET_PATH"], self.pin)

    def test_run_pins_herdr_and_leaves_other_tools_alone(self):
        with mock.patch.object(shell.subprocess, "run", return_value=answer(0, "{}")) as ran:
            shell.run("herdr", "agent", "start", "x")
            shell.run("git", "status")
        self.assertEqual(ran.call_args_list[0].kwargs["env"]["HERDR_SOCKET_PATH"], self.pin)
        self.assertIsNone(ran.call_args_list[1].kwargs["env"])

    def test_to_top_connects_to_it(self):
        with mock.patch.object(tools.socket, "socket") as made:
            Tools()._to_top("w1")
        made.return_value.__enter__.return_value.connect.assert_called_once_with(self.pin)


class Alive(Case):
    """A lookup that fails leaves a run where it was."""

    def snapshot(self, run):
        return dataclasses.asdict(run)

    def test_no_answer_leaves_the_run_exactly_as_it_was(self):
        run = self.start()
        self.assertEqual((run.status, run.phase), ("running", "prompted"))
        before, started = self.snapshot(run), list(self.tools.started)
        self.tools.unanswered = {run.agent}
        run = self.engine.advance(run)
        self.assertEqual(self.snapshot(run), before)
        self.assertEqual((self.tools.started, self.tools.closed), (started, []))
        events = [e["type"] for e in self.engine.store.events(run)]
        self.assertIn("unanswered", events)
        self.assertNotIn("rule_retried", events)

    def test_it_goes_on_once_herdr_answers(self):
        run = self.start()
        self.tools.unanswered = {run.agent}
        run = self.engine.advance(run)
        self.tools.unanswered = set()
        self.tools.statuses[run.agent] = "working"
        self.assertEqual(self.engine.advance(run).status, "running")

    def test_a_real_gone_still_applies_the_rule(self):
        run = self.start()
        self.tools.statuses[run.agent] = "gone"
        run = self.engine.advance(run)
        self.assertEqual(self.tools.started, [run.agent, run.agent])
        self.assertEqual([e["rule"] for e in self.engine.store.events(run) if e["type"] == "rule_retried"], ["agent gone"])

    def test_a_pane_with_an_agent_at_work_gets_no_replacement(self):
        run = self.start()
        before, started = self.snapshot(run), list(self.tools.started)
        self.tools.statuses[run.agent] = "gone"
        self.tools.at_work = {run.pane}
        run = self.engine.advance(run)
        self.assertEqual((run.status, self.tools.started, self.tools.closed), ("running", started, []))
        self.assertIn("unanswered", [e["type"] for e in self.engine.store.events(run)])

    def test_a_free_pane_still_starts_one(self):
        run = self.start()
        self.tools.statuses[run.agent] = "gone"
        self.engine.advance(run)
        self.assertEqual(self.tools.started, [run.agent, run.agent])

    def test_a_parked_prompt_waits_while_herdr_is_silent(self):
        run = self.start()
        self.tools.unanswered = {run.agent}
        self.assertIs(self.engine.answered_prompt(run), run)

    def test_resume_takes_a_silent_agent_for_alive(self):
        run = self.start()
        run.status, run.reason = "parked", "stopped"
        self.tools.unanswered = {run.agent}
        run = self.engine.resume(run)
        self.assertEqual((run.status, run.phase), ("running", "prompted"))


if __name__ == "__main__":
    unittest.main()
