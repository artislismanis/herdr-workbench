"""A usage limit reset early brings back what it cut off, and nothing reaches a pane at the limit menu."""

import isolation  # noqa: F401
import random
import time
import unittest
from unittest import mock

import test_lead_act_done
from fakes import to_draft
from workshop import launch, lead
from workshop.engine_base import CUT_OFF, RETRY_AFTER
from workshop.shell import Unanswered
from workshop.throttle import Throttle

MONDAY, SECOND = 3 * 86400.0, 4 * 86400.0  # weekly resets the refusals give, days after the cut-off
CUT_SAID, AGENT = "The usage limit cut off the last session on this step.", "ws-fd420d-de-1"


class EarlyReset(test_lead_act_done.Limited):
    """Ticks with a live /usage reading, on a real transcript and a real `claude-usage.json`."""

    def setUp(self):
        super().setUp()
        self.log = []
        for name in ("prompt", "tell", "nudge", "close_pane", "start_agent"):
            setattr(self.tools, name, self.logged(name, getattr(self.tools, name)))

    def logged(self, name, call):
        def run(first, *args, **kwargs):
            self.log.append((name, first))
            return call(first, *args, **kwargs)

        return run

    def beat(self, week=None, act=(), minutes=5, five=None):
        """A tick after that long, with what /usage then gives. None leaves a window out."""
        self.now += minutes * 60
        soon = time.strftime("%b %d, %I:%M%p", time.gmtime(self.now + 3600)).replace("AM", "am").replace("PM", "pm")
        read = (("session", five, soon), ("week (all models)", week, "Jan 6, 1am"))
        self.tools.claude_usage = lambda: "\n".join(f"Current {window}: {used}% used · resets {resets} (UTC)" for window, used, resets in read if used is not None)
        launch.read_limits(self.engine)
        return self.tick(act)

    def cut(self, status="idle", week=100, run=None, act=()):
        """The weekly limit cuts the step off, and a tick sees it."""
        run = run or self.start()
        self.transcript(weekly=MONDAY)
        self.tools.statuses[run.step_agent or run.agent] = status
        return self.beat(week, act)

    def stop_on_second_cut(self, status="idle", act=()):
        """The step carried on after the reset, and a second cut-off stopped it."""
        self.cut()
        run = self.at_reset(MONDAY)
        self.transcript(weekly=SECOND)
        self.tools.statuses[run.step_agent or run.agent] = status
        run = self.beat(100, act)
        if status == "blocked":
            run = self.beat(100, act, minutes=11)
        self.assertEqual(run.stands, "stop", run.reason)
        return run

    def at_reset(self, reset):
        """The clock reaches a planned reset, the week reads 0% again, and the run moves on."""
        self.now = max(self.now, reset + RETRY_AFTER)
        self.usage()
        return self.engine.advance(self.engine.store.find("DE-1"))

    def park(self, run, reason):
        self.engine._park(run, reason, "broken")
        self.engine.save(run)

    def at_menu(self):
        run = self.engine.store.find("DE-1")
        agent, pane = run.step_agent or run.agent, run.step_pane or run.pane
        self.tools.statuses[agent] = "blocked"
        return agent, pane, len(self.log)

    def assert_untouched(self, *menus):
        """No key and no prompt reaches a session at the limit menu: its pane is closed and a new one started first."""
        for agent, pane, since in menus:
            closed = started = False
            for name, first in self.log[since:]:
                closed = closed or (name, first) == ("close_pane", pane)
                started = started or closed and (name, first) == ("start_agent", agent)
                if name in ("prompt", "tell", "nudge") and first == agent:
                    self.assertTrue(started, f"{name} reached {agent} at the menu: {self.log[since:]}")

    def sent(self):
        return [name for name, _ in self.log if name != "close_pane"]

    def cut_prompts(self):
        return [p for p in self.tools.prompts if p[1] == CUT_OFF]

    def wait_ends(self, run):
        return [e for e in self.engine.store.events(run) if e.get("held_as") == "limit" and not e["reason"]]


class AWaitEndsEarly(EarlyReset):
    def test_an_idle_agent_is_told_to_carry_on_once_with_the_reset_days_away(self):
        self.assertEqual(self.cut().resumes_at, MONDAY + RETRY_AFTER)
        self.assertEqual((self.beat(0, five=95).resumes_at, self.cut_prompts()), (MONDAY + RETRY_AFTER, []))  # steps are held
        run = self.beat(0, five=10)
        self.assertEqual((self.cut_prompts(), run.resumes_at, run.held), ([(AGENT, CUT_OFF)], 0.0, ""))
        run = self.beat(0)
        self.assertEqual((len(self.cut_prompts()), len(self.wait_ends(run))), (1, 1))

    def test_a_restart_that_waited_on_the_limit_starts_too_once_no_hold_is_on(self):
        self.cut()
        self.tools.statuses[AGENT] = "gone"
        self.assertEqual(self.beat(100).wake_at, MONDAY + RETRY_AFTER)
        sent = len(self.sent())
        self.assertEqual((self.beat(0, five=95).wake_at, len(self.sent())), (MONDAY + RETRY_AFTER, sent))
        run = self.beat(0, five=10)
        self.assertEqual((run.wake_at, run.phase, self.sent()[sent:]), (0.0, "prompted", ["start_agent", "prompt"]))

    def test_99_that_stays_99_or_no_figure_for_the_window_waits_for_the_planned_reset(self):
        self.cut(week=99)
        self.usage(98, MONDAY)  # what only the status line wrote
        self.now += 300
        self.assertEqual((self.tick([]).resumes_at, self.cut_prompts()), (MONDAY + RETRY_AFTER, []))
        for week, five in ((99, None), (None, None), (None, 0)):
            with self.subTest(week=week, five=five):
                run = self.beat(week, five=five)
                self.assertEqual((self.cut_prompts(), run.resumes_at), ([], MONDAY + RETRY_AFTER))

    def test_a_wait_older_code_saved_counts_its_figure_as_100(self):
        run = self.cut()
        run.limit_cut = {}
        self.engine.save(run)
        self.beat(20)
        self.assertEqual(len(self.cut_prompts()), 1)


class TheLimitMenu(EarlyReset):
    def test_it_waits_past_prompt_minutes_then_a_new_session_hears_why(self):
        for fresh, first, planned in ((False, "blocked", False), (True, "blocked", False), (False, "idle", False), (False, "blocked", True)):
            with self.subTest(fresh=fresh, first=first, planned=planned):
                self.setUp()
                self.cut(first, run=self.finish_agent(self.start(), AGENT, "tasks", "VERDICT: READY\n") if fresh else None)
                menu = self.at_menu()
                run = self.beat(100, minutes=30)
                self.assertEqual((run.stands, run.resumes_at), ("working", MONDAY + RETRY_AFTER), run.reason)
                run = self.at_reset(MONDAY) if planned else self.beat(0)
                self.assert_untouched(menu)
                agent, prompt = self.tools.prompts[-1]
                self.assertEqual((agent != menu[0], run.stands, run.phase, self.cut_prompts()), (fresh, "working", "prompted", []))
                self.assertIn(CUT_SAID, prompt)

    def test_an_option_you_picked_leaves_the_agent_alone(self):
        for looks in (1, 2):  # picked before the wait ends, or as the session is to close
            with self.subTest(looks=looks):
                self.setUp()
                self.cut("blocked")
                answers = iter(["blocked"] * looks)
                self.tools.agent_status = lambda name: next(answers, "working")
                sent, closed = len(self.sent()), len(self.tools.closed)
                run = self.beat(0)
                self.assertEqual((len(self.sent()), len(self.tools.closed), run.resumes_at, run.phase), (sent, closed, 0.0, "prompted"))

    def test_a_tick_killed_after_the_close_starts_the_step_at_the_next(self):
        self.cut("blocked")
        menu = self.at_menu()
        with mock.patch.object(self.tools, "start_agent", side_effect=SystemExit):  # the tick's process dies here
            self.assertRaises(SystemExit, self.beat, 0)
        self.engine = self.fresh_engine()
        self.engine.throttle = Throttle(self.usage_file, {}, clock=lambda: self.now)
        run = self.beat(0)
        self.assert_untouched(menu)
        self.assertEqual((run.stands, run.phase, run.wake_at), ("working", "prompted", 0.0), run.reason)
        self.assertIn(CUT_SAID, self.tools.prompts[-1][1])

    def test_a_retry_on_a_run_stopped_at_the_menu_starts_a_new_session_with_the_note(self):
        for note in ("Keep the diff small.", ""):
            with self.subTest(note=note):
                self.setUp()
                run = self.stop_on_second_cut("blocked")
                menu = self.at_menu()
                self.usage()
                run = self.engine.retry(run, note)
                self.assert_untouched(menu)
                self.assertEqual((run.stands, run.phase), ("working", "prompted"), run.reason)
                self.assertIn(note, self.tools.prompts[-1][1])
                self.assertIn(CUT_SAID, self.tools.prompts[-1][1])

    def test_resume_in_act_replaces_a_session_at_the_menu_after_a_failed_retry(self):
        run = self.start()  # stopped before any tick saw the cut-off, as a failed retry leaves it
        self.transcript(weekly=MONDAY)
        menu = self.at_menu()
        self.park(run, "tasks failed: agent_blocked. Look in the agent's pane for what it shows.")
        self.assertEqual(self.beat(100, ["resume"]).stands, "stop")
        self.assertEqual(self.beat(0, ["resume"]).stands, "working")
        self.assert_untouched(menu)
        self.assertIn(CUT_SAID, self.tools.prompts[-1][1])

    def test_no_answer_from_herdr_is_no_menu(self):
        run = self.cut("blocked")

        def silent(name):
            raise Unanswered("herdr said nothing")

        self.tools.agent_status = silent
        self.assertFalse(self.engine._at_limit_menu(run, AGENT))


    def test_a_step_that_owes_a_new_session_never_passes_unread(self):
        run, step = self.start(), {"id": "review", "verdict": ["PASS"], "read_only": True}
        run.limit_cut, run.passed = {"replace": "review"}, {"review": ["tree", "head"]}
        self.tools.snapshot, self.tools.contains = lambda work: "tree", lambda work, head: True
        self.assertFalse(self.engine._unchanged(run, step))


class AStoppedRun(EarlyReset):
    def test_resume_in_act_runs_it_again_once_with_the_reset_days_away(self):
        self.stop_on_second_cut(act=["resume"])
        self.assertEqual(self.beat(100, ["resume"]).stands, "stop")
        self.assertEqual(self.beat(0, ["resume"]).stands, "working")
        went = len(self.sent())
        self.beat(0, ["resume"])
        self.assertEqual((len(self.sent()), len(self.resumes())), (went, 1))

    def test_an_early_start_leaves_the_planned_reset_its_go(self):
        self.stop_on_second_cut(act=["resume"])
        run = self.beat(0, ["resume"])
        self.transcript(weekly=SECOND)
        self.park(run, "tasks finished without writing tasks.md.")
        self.assertEqual(self.beat(99, ["resume"]).stands, "stop")
        self.now = SECOND + RETRY_AFTER
        self.usage()
        self.assertEqual((self.beat(None, ["resume"], minutes=0).stands, len(self.resumes())), ("working", 2))

    def test_a_stop_older_code_recorded_counts_its_figure_as_100(self):
        run = self.stop_on_second_cut(act=["resume"])
        lead.write(self.engine.store.files(run), {"resume": {"since": run.started_at, "at": SECOND + RETRY_AFTER}})
        self.assertEqual(self.beat(20, ["resume"]).stands, "working")


class StaysWhereItIs(EarlyReset):
    """A stop for any other reason, a hold or no `resume`: it stays after usage falls."""

    def assert_stays(self, run, act=("resume",)):
        sent, stands = len(self.sent()), run.stands
        self.beat(100, act)
        run = self.beat(0, act)
        self.assertEqual((run.stands, len(self.sent()), self.resumes()), (stands, sent, []), run.reason)

    def test_a_permission_prompt(self):
        self.start()
        self.tools.statuses[AGENT] = "blocked"
        self.beat(100, ["resume"])
        run = self.beat(100, ["resume"], minutes=11)
        self.assertEqual(run.stands, "stop")
        self.assert_stays(run)

    def test_a_question(self):
        run = self.start()
        (self.kept() / "ask.md").write_text("Ask: Which one?\nWhy now: It matters.\nOption 1: This. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        self.tools.statuses[AGENT] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(run.stands, "wait", run.reason)
        self.assert_stays(run)

    def test_a_failed_test(self):
        pipeline = to_draft()
        next(s for s in pipeline["steps"] if s["id"] == "qa").pop("then")
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source, commands={"qa": "false"})
        run = self.finish_agent(run, AGENT, "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "build")
        (self.engine.store.files(run) / "qa.exit").write_text("1\n", encoding="utf-8")
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.current["id"]), ("stop", "qa"), run.reason)
        self.assert_stays(run)

    def test_a_hold_or_no_resume_in_act(self):
        for hold, act in (("Not yet.", ["resume"]), ("", [])):
            with self.subTest(hold=hold, act=act):
                self.setUp()
                run = self.stop_on_second_cut(act=act)
                run.hold_reason = hold
                self.engine.save(run)
                self.assert_stays(run, act)


class Properties(EarlyReset):
    """Generated from fixed seeds."""

    def test_two_ticks_on_one_early_reset_start_a_run_once(self):
        for seed in range(40):
            rng = random.Random(seed)
            path, figure, reading = rng.choice(["idle", "blocked", "gone", "stopped"]), rng.choice([99, 100]), rng.choice([0, 1, 50, 98, 99, 100])
            with self.subTest(seed=seed, path=path, figure=figure, reading=reading):
                self.setUp()
                if path == "stopped":
                    self.stop_on_second_cut(act=["resume"])
                    figure = 100
                else:
                    self.cut("blocked" if path == "blocked" else "idle", week=figure)
                if path == "gone":
                    self.tools.statuses[AGENT] = "gone"
                    self.beat(figure)
                before = len(self.sent())
                run = self.beat(reading, ["resume"])
                went, ends = len(self.sent()), len(self.wait_ends(run))
                self.assertEqual(went > before, reading < figure and not self.throttle.hold_steps())
                run = self.beat(reading, ["resume"])
                self.assertEqual((len(self.sent()), len(self.wait_ends(run))), (went, ends))

    def test_nothing_is_ever_sent_to_a_pane_at_the_limit_menu(self):
        for seed in range(60):
            rng = random.Random(seed)
            with self.subTest(seed=seed):
                self.setUp()
                self.cut("blocked")
                menus = [self.at_menu()]
                for _ in range(10):
                    run = self.engine.store.find("DE-1")
                    act = rng.choice([(), ("resume",)])
                    op = rng.choice(["beat", "beat", "beat", "reset", "again", *(["retry", "note", "resume"] if run.stands == "stop" else [])])
                    if op == "beat":
                        self.beat(rng.choice([None, 0, 50, 99, 100]), act, minutes=rng.choice([1, 11, 40]), five=rng.choice([10, 95]))
                    elif op == "reset":
                        self.at_reset(max(run.resumes_at, run.wake_at))
                    elif op == "again":
                        self.transcript(weekly=self.now + MONDAY)
                        menus.append(self.at_menu())
                    elif op == "resume":
                        self.engine.resume(run)
                    else:
                        self.engine.retry(run, "Carry on." if op == "note" else "")
                    self.assert_untouched(*menus)


if __name__ == "__main__":
    unittest.main()
