import isolation  # noqa: F401
import contextlib
import hashlib
import io
import json
import os
import unittest
from unittest import mock

from workshop.__main__ import main
from workshop.engine import hooks_of
from workshop.tools import lead_brief
from cli_patch import cli_patch
from fakes import HOOKS, Case

SWAPPED = '{"hooks": {"Stop": ["y"]}}'
BOARD = {"via": "board"}
TERMINAL = {"claude": False, "tty": True}


class Stopped(Case):
    """`main` against a real engine, on a run stopped for changed hooks. With nothing said, the command is the Lead's."""

    def setUp(self):
        super().setUp()
        (self.root / "config.toml").write_text(f'[repos.repo]\npath = "{self.root}"\n', encoding="utf-8")

    def change_hooks(self, settings=HOOKS):
        self.tools.files_on_disk[self.tools.work / ".claude" / "settings.json"] = settings

    def stopped(self, later=False):
        """Stopped before the first agent starts, or `later` at a step that has one to go back to."""
        if later:
            run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
            self.change_hooks()
            run = self.finish_agent(run, run.step_agent, "implement")
        else:
            self.change_hooks()
            run = self.start()
        self.assertEqual((run.status, bool(run.hooks_pending)), ("parked", True))
        self.before = (run.reason, list(self.tools.started), len(self.tools.prompts))
        return run

    def run_main(self, *argv, via="", claude=True, tty=False):
        env = {"WORKSHOP_CONFIG": str(self.root / "config.toml"), "XDG_STATE_HOME": str(self.root / "xdg"), "WORKSHOP_VIA": via, "CLAUDECODE": "1" if claude else ""}
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env), mock.patch("sys.stdin", mock.Mock(**{"isatty.return_value": tty})), cli_patch("Engine", return_value=self.engine), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def now_at(self):
        return self.engine.store.find("repo/DE-1")

    def accepted(self):
        return [e for e in self.engine.store.history() if e["type"] == "hooks_accepted"]

    def assert_nothing_accepted(self):
        run = self.now_at()
        self.assertEqual((run.status, run.hooks_accepted, self.accepted()), ("parked", [], []))
        self.assertEqual((run.reason, self.tools.started, len(self.tools.prompts)), self.before)

    def decision(self):
        code, out, err = self.run_main("needs-you", "--json")
        self.assertEqual(code, 0, err)
        [one] = json.loads(out)["decisions"]
        return str(one["number"])

    def test_the_leads_retry_accepts_nothing(self):
        for later, argv in ((False, ()), (False, ("They're", "fine")), (True, ("--to", "implement"))):
            with self.subTest(argv=argv):
                self.setUp()
                self.stopped(later)
                code, _, err = self.run_main("retry", "repo/DE-1", *argv)
                self.assertEqual(code, 0, err)
                self.assert_nothing_accepted()

    def test_your_retry_accepts_them_and_the_run_goes_on(self):
        for who in (BOARD, TERMINAL):
            for later, argv in ((False, ()), (False, ("They're", "fine")), (True, ("--to", "implement"))):
                with self.subTest(who=who, argv=argv):
                    self.setUp()
                    self.stopped(later)
                    code, _, err = self.run_main("retry", "repo/DE-1", *argv, **who)
                    self.assertEqual(code, 0, err)
                    self.assertEqual((self.now_at().status, len(self.accepted())), ("running", 1))

    def assert_stopped_over_swapped_hooks(self):
        run = self.now_at()
        self.assertEqual((run.status, run.hooks_accepted, self.accepted()), ("parked", [], []))
        self.assertEqual((self.tools.started, len(self.tools.prompts)), self.before[1:])
        mark = hashlib.sha256(hooks_of(SWAPPED).encode()).hexdigest()[:12]
        self.assertIn(f"The hooks changed since the last stop. Short hash: {mark} for .claude/settings.json.", run.reason)

    def test_hooks_swapped_before_your_retry_stop_it_again_and_say_so(self):
        for who in (BOARD, TERMINAL):
            for later, argv in ((False, ()), (False, ("They're", "fine")), (True, ("--to", "implement"))):
                with self.subTest(who=who, argv=argv):
                    self.setUp()
                    self.stopped(later)
                    self.change_hooks(SWAPPED)
                    code, _, err = self.run_main("retry", "repo/DE-1", *argv, **who)
                    self.assertEqual(code, 0, err)
                    self.assert_stopped_over_swapped_hooks()

    def test_hooks_swapped_before_the_leads_retry_or_a_resume_give_a_stop_that_says_so(self):
        for command in ("retry", "resume"):
            with self.subTest(command=command):
                self.setUp()
                self.stopped()
                self.change_hooks(SWAPPED)
                for _ in range(2):
                    code, _, err = self.run_main(command, "repo/DE-1")
                    self.assertEqual(code, 0, err)
                    self.assert_stopped_over_swapped_hooks()

    def test_the_leads_answer_accepts_nothing(self):
        self.stopped()
        code, _, err = self.run_main("answer", "repo/DE-1", "Run it again")
        self.assertEqual(code, 0, err)
        self.assertEqual((self.now_at().status, self.accepted(), self.tools.started), ("parked", [], []))

    def test_the_leads_pass_accepts_nothing(self):
        self.stopped()
        code, _, err = self.run_main("pass", "repo/DE-1")
        self.assertEqual(code, 0, err)
        self.assertEqual((self.now_at().status, self.accepted(), self.tools.started), ("parked", [], []))

    def test_the_leads_rethink_accepts_nothing(self):
        self.stopped()
        code, _, err = self.run_main("rethink", "repo/DE-1")
        self.assertEqual(code, 1)
        self.assertIn("has no plan to make again", err)
        self.assert_nothing_accepted()

    def test_the_leads_decide_runs_a_retry_that_accepts_nothing(self):
        self.stopped()
        code, _, err = self.run_main("decide", self.decision(), "yes")
        self.assertEqual(code, 0, err)
        self.assertIn("retried", [e["type"] for e in self.engine.store.history()])
        self.assert_nothing_accepted()

    def test_the_same_option_picked_on_the_board_accepts_them(self):
        self.stopped()
        code, _, err = self.run_main("decide", self.decision(), "yes", **BOARD)
        self.assertEqual(code, 0, err)
        self.assertEqual((self.now_at().status, len(self.accepted())), ("running", 1))


class Brief(unittest.TestCase):
    def test_it_tells_the_lead_that_you_have_to_retry(self):
        for tickets in ("", "[ai]"):
            with self.subTest(tickets=tickets):
                self.assertIn("A `workshop retry` from this chat never accepts changed hooks, even after the person says yes. Ask them to retry on the board or in their own terminal.", lead_brief(tickets))


if __name__ == "__main__":
    unittest.main()
