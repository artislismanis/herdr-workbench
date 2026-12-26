"""A usage limit reset early brings back what it cut off, and nothing reaches a pane at the limit menu."""

import isolation  # noqa: F401
import json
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

ASK = "Ask: Which one?\nWhy now: It matters.\nOption 1: This. Fine.\nRecommendation: 1, as it is fine.\n"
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

    def test_no_way_out_of_a_wait_of_days_counts_against_the_deadline(self):
        for path in ("idle", "blocked", "gone", "typed"):
            for planned in (False, True):
                with self.subTest(path=path, planned=planned):
                    self.setUp()
                    self.start()
                    self.tools.statuses[AGENT] = "working"
                    self.beat(50)
                    self.now += 25 * 60
                    self.cut("blocked" if path == "blocked" else "idle", run=self.engine.store.find("DE-1"))  # 35 of the 90 minutes to its deadline are gone
                    cut_at = self.now
                    if path == "gone":
                        self.tools.statuses[AGENT] = "gone"
                        self.beat(100)
                    self.beat(100, minutes=2880)
                    if path == "typed":
                        self.tools.statuses[AGENT] = "working"
                    if planned:
                        self.now = MONDAY + RETRY_AFTER
                        self.throttle.limits["weekly_pace_stop"] = 1  # a hold after the reset is part of the wait
                        self.beat(99, minutes=0)
                        self.assertTrue(self.throttle.hold_steps())
                        self.throttle.limits["weekly_pace_stop"] = 1000
                    self.tools.lined = [(cut_at, self.now + 300)]  # a suite in line all through the wait, which must not come off twice
                    run = self.beat(0)
                    self.assertEqual((run.stands, run.phase, run.resumes_at, run.wake_at), ("working", "prompted", 0.0, 0.0), run.reason)
                    self.tools.statuses[AGENT] = "unknown"
                    self.assertEqual(self.beat(0, minutes=54).stands, "working", self.engine.store.find("DE-1").reason)
                    self.assertIn("passed its deadline of 90 minutes", self.beat(0, minutes=2).reason)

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

    def test_a_verdict_or_a_premise_written_in_an_open_turn_ends_no_wait(self):
        for name, text in (("tasks.md", "VERDICT: READY\n"), ("premise.md", "PREMISE: It rounds down.\n")):
            with self.subTest(name=name):
                self.setUp()
                run = self.start()
                run.diagnosis = {"tasks": "asked"} if name == "premise.md" else {}
                (self.kept() / name).write_text(text, encoding="utf-8")
                self.cut("blocked", run=run)
                menu = self.at_menu()
                self.assertEqual(self.beat(100, minutes=30).resumes_at, MONDAY + RETRY_AFTER)
                run = self.beat(0)
                self.assert_untouched(menu)
                self.assertEqual((run.stands, run.current["id"], run.phase), ("working", "tasks", "prompted"), run.reason)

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
        for status in ("idle", "blocked"):  # blocked is a second cut-off at the limit menu
            with self.subTest(status=status):
                self.setUp()
                self.stop_on_second_cut(status, act=["resume"])
                menus = [self.at_menu()] if status == "blocked" else []
                self.assertEqual(self.beat(100, ["resume"]).stands, "stop")
                self.assertEqual(self.beat(0, ["resume"]).stands, "working")
                went = len(self.sent())
                self.beat(0, ["resume"])
                self.assertEqual((len(self.sent()), len(self.resumes())), (went, 1))
                self.assert_untouched(*menus)

    def test_an_early_start_leaves_the_planned_reset_its_go(self):
        self.stop_on_second_cut(act=["resume"])
        run = self.beat(0, ["resume"])
        self.transcript(weekly=SECOND)
        self.engine._park(run, "tasks finished without writing tasks.md.", "report")
        self.engine.save(run)
        self.assertEqual(self.beat(99, ["resume"]).stands, "stop")
        self.now = SECOND + RETRY_AFTER
        self.usage()
        self.assertEqual((self.beat(None, ["resume"], minutes=0).stands, len(self.resumes())), ("working", 2))

    def test_a_stop_older_code_recorded_counts_its_figure_as_100(self):
        run = self.stop_on_second_cut(act=["resume"])
        lead.write(self.engine.store.files(run), {"resume": {"since": run.started_at, "at": SECOND + RETRY_AFTER}})
        self.assertEqual(self.beat(20, ["resume"]).stands, "working")

    def test_a_resume_you_made_after_the_reset_waits_for_no_other(self):
        self.stop_on_second_cut("blocked")
        menu = self.at_menu()
        self.engine.resume(self.beat(0), person=True)
        self.beat(1)
        run = self.beat(2)
        self.assert_untouched(menu)
        self.assertEqual((run.stands, run.phase, run.resumes_at), ("working", "prompted", 0.0), run.reason)
        self.assertIn(CUT_SAID, self.tools.prompts[-1][1])

    def test_a_stop_first_looked_at_after_the_reset_waits_for_no_other(self):
        run = self.stop_on_second_cut()
        run.hold_reason = "Not yet."
        self.engine.save(run)
        run = self.beat(0, ["resume"])
        run.hold_reason = ""
        self.engine.save(run)
        self.beat(1, ["resume"])
        self.assertEqual(self.beat(2, ["resume"]).stands, "working")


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
        (self.kept() / "ask.md").write_text(ASK, encoding="utf-8")
        self.tools.statuses[AGENT] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(run.stands, "wait", run.reason)
        self.assert_stays(run)

    def test_a_question_left_open_at_the_limit_menu(self):
        for planned, name in ((False, "ask.md"), (True, "ask.md"), (False, "protected-edit.md")):
            with self.subTest(planned=planned, name=name):
                self.setUp()
                run = self.start()
                (self.kept() / name).write_text(ASK, encoding="utf-8")
                self.cut("blocked", run=run, act=["resume"])
                run = self.beat(100, ["resume"], minutes=11)
                self.assertEqual(run.stands, "stop", run.reason)
                if planned:
                    self.now = MONDAY + RETRY_AFTER
                self.assert_stays(run)
                self.assertEqual((self.kept() / name).read_text(encoding="utf-8"), ASK)

    def test_a_question_left_by_an_agent_that_went_gets_no_look_from_the_operator(self):
        for name in ("ask.md", "protected-edit.md"):
            with self.subTest(name=name):
                self.setUp()
                run = self.start()
                (self.kept() / name).write_text(ASK, encoding="utf-8")
                self.tools.replies = [json.dumps({"retry": True, "note": "Carry on.", "why": "It looks passing."})]
                run = self.cut("gone", run=run, act=["resume"])
                self.assertEqual(run.stands, "stop", run.reason)
                self.assert_stays(run)
                self.assertEqual((self.model_calls(run), (self.kept() / name).read_text(encoding="utf-8")), ([], ASK))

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

    def no_limit(self, rng):
        """Looks at a run whose agent talks of the limit and never meets it. Each asserts where the run must stand and whether an agent had to start."""
        run, status, since, owed, tried, seen = self.start(), "", 0.0, False, set(), set()
        for _ in range(20):
            sent, held, minutes, stands, words = len(self.sent()), self.throttle.hold_steps(), rng.choice([1, 2]), run.stands, ""
            if rng.random() < 0.3:
                self.transcript(notice=False)
            retried = stands == "stop" and status != "asked and gone" and rng.random() < 0.5
            if retried:
                self.engine.retry(run)
                status, stands, owed = "", "working", True
            elif stands == "working" and not owed:
                last, status = status, rng.choice(["working", "unknown", *["blocked"] * 6, *["gone", "idle"] * 4, "asked", "asked and gone", "done"])
                self.tools.statuses[AGENT] = {"asked": "idle", "asked and gone": "gone", "done": "idle"}.get(status, status)
                if status == "blocked":
                    minutes = rng.choice([1, 11]) if last == status else minutes
                    since = since if last == status else self.now + minutes * 60
                    if self.now + minutes * 60 - since > 600:
                        stands, words = "stop", "is waiting for an answer in its pane"
                elif status in ("gone", "idle"):  # started again once for each, then a stop
                    owed = status not in tried
                    if not owed:
                        stands, words = "stop", "has gone" if status == "gone" else "finished without writing"
                    tried.add(status)
                elif status.startswith("asked"):
                    (self.kept() / "ask.md").write_text(ASK, encoding="utf-8")
                    stands, words = ("stop", "has gone") if status == "asked and gone" else ("wait", "Which one?")
                elif status == "done":
                    (self.kept() / "tasks.md").write_text("VERDICT: READY\n", encoding="utf-8")
                    owed = True
            run = self.beat(rng.choice([None, 0, 50, 99, 100]), rng.choice([(), ("resume",)]), minutes=minutes, five=rng.choice([None, 10, 95]))
            went = owed and (not self.throttle.hold_steps() or retried and not held)
            self.assertEqual((run.stands, len(self.sent()) > sent, run.resumes_at, run.limit_cut), (stands, went, 0.0, {}), f"{status}: {run.reason}")
            self.assertIn(words, run.reason)
            self.assertEqual((run.current["id"] == "tasks", self.resumes()), (status != "done", []))
            owed = owed and not went
            seen.add((status, stands))
            if status == "done":
                break
            status = "" if went else status
        return seen

    def test_a_run_with_no_limit_in_its_transcript_goes_as_it_did_before(self):
        seen = set()
        for seed in range(40):
            with self.subTest(seed=seed):
                self.setUp()
                seen |= self.no_limit(random.Random(seed))
        stops = {(status, "stop") for status in ("blocked", "gone", "idle", "asked and gone")}
        self.assertLessEqual({("", "working"), ("gone", "working"), ("idle", "working"), ("asked", "wait"), ("done", "working"), *stops}, seen)

    def planned(self, rng, path):
        """A cut-off with no reading below its figure. The run goes on at the planned reset and no sooner."""
        figure, at = rng.choice([0, 60, 90, 95, 99, 100]), MONDAY + RETRY_AFTER
        self.throttle.limits["weekly_pace_stop"] = 1000  # a hold at a high week would hide a start that came early
        if path == "stopped":
            self.stop_on_second_cut(act=["resume"])
            figure, at = 100, 5 * 86400 + 3600 + RETRY_AFTER  # at 100% the reset /usage gives, Jan 6, is the later one
        else:
            self.cut("blocked" if path == "blocked" else "idle", week=figure)
        if path == "gone":
            self.tools.statuses[AGENT] = "gone"
        stands, sent = "stop" if path == "stopped" else "working", len(self.sent())
        for _ in range(rng.randint(1, 5)):
            week = rng.choice([None, *(week for week in (90, 95, 99, 100) if week >= figure)])
            run = self.beat(week, ["resume"], minutes=rng.choice([1, 11, 200]), five=rng.choice([None, 10, 95]))
            self.assertEqual((run.stands, len(self.sent())), (stands, sent), run.reason)
        for now, went in ((at - 1, False), (at, True)):
            self.now = now
            self.usage()
            run = self.beat(None, ["resume"], minutes=0)
            self.assertEqual(len(self.sent()) > sent, went, f"at {now}: {run.reason}")
        self.assertEqual(len(self.cut_prompts()), path in ("idle", "stopped"))  # its own session is told, a new one gets the step

    def test_with_no_early_reset_a_run_goes_on_at_the_planned_one(self):
        for seed in range(40):
            path = ("idle", "gone", "stopped", "blocked")[seed % 4]
            with self.subTest(seed=seed, path=path):
                self.setUp()
                self.planned(random.Random(seed), path)

    def test_without_resume_in_act_a_stopped_run_stays_with_you(self):
        for seed in range(40):
            rng = random.Random(seed)
            act = rng.sample(["fix", "land", "merge", "tickets"], rng.randint(0, 4))
            with self.subTest(seed=seed, act=act):
                self.setUp()
                status = rng.choice(["idle", "blocked"])
                self.stop_on_second_cut(status, act)
                sent = len(self.sent())
                for _ in range(8):
                    if status == "idle":  # a pane that leaves the menu is one you answered
                        self.tools.statuses[AGENT] = rng.choice(["idle", "blocked", "gone", "unknown"])
                    if rng.random() < 0.2:
                        self.now = max(self.now, SECOND + RETRY_AFTER)
                        self.usage()
                    run = self.beat(rng.choice([None, 0, 50, 99, 100]), act, minutes=rng.choice([1, 11, 600]), five=rng.choice([None, 10, 95]))
                    self.assertEqual((run.stands, len(self.sent()), self.resumes()), ("stop", sent, []), run.reason)


if __name__ == "__main__":
    unittest.main()
