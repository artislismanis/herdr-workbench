"""Each stop and hold carries one word from a list, in the run file and in the event: docs/reference/run-files.md, "The reason code of a stop"."""

import isolation  # noqa: F401
import ast
import json
import random
import re
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from unittest import mock

import test_diff_rules
import test_lead
import test_note
import test_plan_clash
import test_protected_edit
from fakes import Case, stacked_on_a_conflict
from test_events import sources
from test_run_outcome import figures, log, writes
from test_stop_kinds import CLI_ONLY
from workshop import lead, rules, tick
from workshop.engine import Engine
from workshop.engine_base import Park, route_code
from workshop.events import EVENTS, render
from workshop.features import hold
from workshop.launch import state_root
from workshop.leaks import SecretRefused
from workshop.pipeline import PipelineError
from workshop.reason_codes import CODES, ON_HOLD, UNKNOWN, code_of
from workshop.shell import Limited, ToolError
from workshop.stats import stats_data
from workshop.store import Run, Store, run_from
from workshop.tools import CommitRefused, Conflict, Shadowed

DOCS = Path(__file__).resolve().parents[3] / "docs/reference"
STOPPED = ("parked", "waiting")
ACTS = {"lead": {"act": ["fix", "resume"]}, "repos": {}}
BAD = [None, 7, True, ["gate"], {"gate": 1}, "", "Gate", "no-such-code"]

PLACE = {"Park": 1, "_park": 2, "_wait": 2, "_stopped": 3, "ask_again": 2, "hold_back": 1}  # where the code sits among the arguments
CARRIED = {"code", "code_of(stop)", "gate_code(step)", "route_code(step, verdict)", "found.reason_code", "missing.reason_code", "ON_HOLD"}  # a code found as it runs, which the functions check
REFUSALS = {("engine.py", "start"), ("engine_interventions.py", "talk"), ("engine_planning.py", "_clear_branch"), ("engine_planning.py", "_onto_new_base"), ("engine_reviews.py", "_catch_up")}  # these refuse a command, so no run stops
SETS_CODE = {"_park", "_wait", "stopped_by", "hold_back"}
HOLDS = ("held", "hold_reason", "waits_on")


def coded(arg):
    if isinstance(arg, ast.IfExp):
        return coded(arg.body) and coded(arg.orelse)
    return arg.value in CODES if isinstance(arg, ast.Constant) else ast.unparse(arg) in CARRIED


def called(call):
    return getattr(call.func, "attr", getattr(call.func, "id", ""))


def uncoded(name, source):
    """Each place in one file that stops or holds a run and gives no code."""
    if name in {*CLI_ONLY, "without_me.py"}:
        return
    tree = ast.parse(source)
    refusals = {id(n) for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) and (name, f.name) in REFUSALS for n in ast.walk(f)}
    for call in (n for n in ast.walk(tree) if isinstance(n, ast.Call) and id(n) not in refusals):
        kind = called(call)
        given = {k.arg: k.value for k in call.keywords}
        if kind in PLACE and ast.unparse(call) not in ("run.hold_back('')", "super().__init__(message)"):
            code = call.args[PLACE[kind]] if len(call.args) > PLACE[kind] else given.get("code")
            if code is None or not coded(code):
                yield f"{name}:{call.lineno} {kind}"
        elif kind == "event" and any(isinstance(a, ast.Constant) and a.value in ("parked", "waiting", "held", "files_held") for a in call.args) and "reason_code" not in given:
            yield f"{name}:{call.lineno} event"
    for f in (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)):
        wrote = list(writes(f))
        stops = {field for _, field, value in wrote if field in HOLDS and value != "" or field == "status" and value in STOPPED and "reason" in {one for _, one, _ in wrote}}
        sets = {called(c) for c in ast.walk(f) if isinstance(c, ast.Call)} & SETS_CODE or "reason_code" in {field for _, field, _ in wrote}
        if "held" in stops or stops and not sets:
            yield f"{name}:{f.lineno} {f.name}"


class EachPlace(unittest.TestCase):
    def test_each_stop_and_hold_in_the_code_gives_a_code(self):
        self.assertEqual([one for path in sources() if path.name != "store.py" for one in uncoded(path.name, path.read_text(encoding="utf-8"))], [])

    def test_a_made_up_one_with_no_code_is_found(self):
        for line in (
            'raise Park("Stop.")',
            'raise Park("Stop.", "made-up")',
            'raise Park("Stop.", "gate" if step else "made-up")',
            'raise Park("Stop.", word)',
            'engine._park(run, "Stop.")',
            'self._wait(run, "Which?")',
            'self._stopped(run, step, "Stop.")',
            'engine.ask_again(run, "Which?")',
            'run.hold_back("Held.")',
            'run.held = "Held."',
            'run.hold_reason = "Held."',
            'run.waits_on, run.reason = holder, "Held."',
            'run.status, run.reason = "parked", "Stop."',
            'run.status = "waiting"; run.reason = "Which?"',
            'setattr(run, "held", why)',
            'store.event(run, "parked", reason="Stop.")',
            'store.event(run, "held", reason="")',
        ):
            with self.subTest(line):
                self.assertTrue(list(uncoded("new.py", f"def new(run, step, why):\n    {line}\n")))

    def test_the_finder_sees_the_stops_there_are(self):
        found = [called(n) for path in sources() for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))) if isinstance(n, ast.Call)]
        self.assertGreater(sum(found.count(kind) for kind in PLACE), 120)


class Codes(Case):
    def saved(self, run):
        return self.engine.store.load(run.repo, run.key)

    def last(self, run, kind):
        return [e for e in self.engine.store.events(run) if e["type"] == kind][-1]

    def test_a_stop_or_a_wait_with_no_code_from_the_list_is_refused(self):
        run = self.start()
        for stops in (self.engine._park, self.engine._wait):
            with self.subTest(stops.__name__):
                with self.assertRaises(TypeError):
                    stops(run, "Stop.")
                for code in ("", "made-up", None):
                    with self.assertRaisesRegex(ValueError, "isn't a reason code"):
                        stops(run, "Stop.", code)
                self.assertEqual((run.status, run.reason), ("running", ""))
        with self.assertRaisesRegex(ValueError, "isn't a reason code"):
            Park("Stop.", "made-up")
        with self.assertRaisesRegex(ValueError, "isn't a reason code"):
            run.hold_back("Held.")
        self.assertEqual(run.held, "")

    def test_each_code_reads_back_from_the_run_file_and_the_event(self):
        for code in CODES:
            for stops, kind in ((self.engine._park, "parked"), (self.engine._wait, "waiting")):
                with self.subTest(code, kind=kind):
                    self.setUp()
                    run = self.start()
                    getattr(self.engine, stops.__name__)(run, f"Stopped for {code}.", code)
                    self.engine.save(run)
                    saved = self.saved(run)
                    self.assertEqual((saved.status, saved.reason, saved.reason_code), (kind, f"Stopped for {code}.", code))
                    self.assertEqual(self.last(run, kind)["reason_code"], code)

    def test_an_error_gives_the_code_of_its_kind(self):
        for error, code in (
            (Park("x", "gate"), "gate"), (Park("x"), UNKNOWN), (Limited("x"), "github"), (Conflict("x"), "conflict"), (Shadowed("x"), "changed"), (SecretRefused("x"), "rule"), (CommitRefused("x"), "failed"),
            (ToolError("x"), "broken"), (PipelineError("x"), "broken"), (OSError("x"), UNKNOWN), (KeyError("x"), UNKNOWN), (ValueError("x"), UNKNOWN),
        ):
            with self.subTest(type(error).__name__, code=code):
                self.assertEqual(code_of(error), code)

    def test_an_error_in_a_step_stops_or_holds_the_run_with_its_code(self):
        for error, status, code in ((ToolError("x"), "parked", "broken"), (Park("x", "changed"), "parked", "changed"), (KeyError("x"), "parked", UNKNOWN), (Limited("x"), "running", "github")):
            with self.subTest(type(error).__name__):
                self.setUp()
                run = self.start()
                with mock.patch.object(self.engine, "_agent", side_effect=error):
                    run = self.engine.advance(run)
                self.assertEqual((run.status, self.saved(run).reason_code), (status, code))
                self.assertEqual(self.last(run, "parked" if status == "parked" else "held")["reason_code"], code)

    def test_a_park_route_gets_its_code_from_the_step_and_the_verdict(self):
        """A pipeline saved before the codes has only the text of the route."""
        run = self.start()
        for step, verdict, code in (("tasks", "BLOCKED", "question"), ("tasks", "NEEDS_YOU", "question"), ("qa", "FAILED", "failed"), ("live", "COULD_NOT_RUN", "failed"), ("fix-conflict", "BLOCKED", "conflict"), ("restack", "FAILED", "conflict"), ("mine", "REJECTED", "gate"), ("mine", "ODD", "question")):
            with self.subTest(step=step, verdict=verdict), self.assertRaises(Park) as stop:
                self.engine._follow(run, {"id": step}, {"park": "It stopped."}, verdict, "See r.md.")
            self.assertEqual((stop.exception.reason_code, route_code({"id": step}, verdict), str(stop.exception)), (code, code, "It stopped. See r.md."))

    def test_a_blocked_step_stops_with_a_code(self):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: BLOCKED\n")
        self.assertEqual((run.status, self.saved(run).reason_code), ("parked", "question"))

    def test_the_usage_limit_holds_with_a_code_and_lifts_with_none(self):
        run = self.start()
        run.phase = ""
        self.throttle.held = "Week at 95%."
        run = self.engine.advance(run)
        self.assertEqual((run.status, self.saved(run).held, self.saved(run).reason_code), ("running", "Week at 95%.", "usage"))
        self.assertEqual(self.last(run, "held")["reason_code"], "usage")
        self.throttle.held = ""
        run = self.engine.advance(run)
        self.assertEqual((run.status, self.saved(run).held, self.saved(run).reason_code), ("running", "", ""))
        self.assertEqual((self.last(run, "held")["reason"], self.last(run, "held")["reason_code"]), ("", ""))

    def test_a_held_run_saved_with_no_code_goes_on_and_its_next_hold_has_one(self):
        run = self.start()
        run.phase = ""
        run.held = self.throttle.held = "Week at 95%."
        self.engine.store.save(run)
        run = self.saved(run)
        self.assertEqual((run.status, run.held, run.reason_code), ("running", "Week at 95%.", ""))
        self.assertEqual(self.engine.advance(run).reason_code, "usage")
        self.throttle.held = ""
        run = self.engine.advance(self.saved(run))
        self.assertEqual((run.status, run.phase, run.reason_code), ("running", "prompted", ""))

    def test_a_file_hold_has_a_code_until_it_ends(self):
        run = self.start()
        with mock.patch.object(self.engine, "_file_hold", return_value=("DE-0", "Waits for DE-0.")):
            self.assertTrue(self.engine._held_for_files(run))
        self.engine.save(run)
        self.assertEqual((self.saved(run).status, self.saved(run).reason, self.saved(run).reason_code), ("running", "Waits for DE-0.", "files"))
        self.assertEqual(self.last(run, "files_held")["reason_code"], "files")
        self.assertFalse(self.engine._held_for_files(run))
        self.engine.save(run)
        self.assertEqual((self.saved(run).reason, self.saved(run).reason_code), ("", ""))

    def asked(self):
        run = self.start()
        (self.kept() / "ask.md").write_text("Ask: Which API?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        self.tools.statuses[run.agent] = "idle"
        return self.engine.advance(run)

    def test_an_agent_that_asks_is_a_question_or_denied(self):
        for text, denials, code in (({}, [], "question"), ({"a": "git push --force"}, [("a", "Bash", "bash_rule")], "denied")):
            with self.subTest(code):
                self.setUp()
                self.tools.denied_text, self.tools.denials = text, denials
                run = self.asked()
                self.assertEqual((run.status, self.saved(run).reason_code), ("waiting", code))

    def test_each_act_that_sets_a_run_going_clears_the_code(self):
        def gate(run):
            run.pipeline["steps"].insert(run.step, {"id": "yes", "stage": "plan", "kind": "gate", "report": "tasks", "go": "Go", "change": "Change"})
            self.engine.save(run)
            return self.engine.retry(run)

        for act, stop, code, goes in (
            ("retry", lambda: self.park_gone(self.start()), "broken", self.engine_does("retry")),
            ("pass", lambda: self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: BLOCKED\n"), "question", self.engine_does("accept")),
            ("answer", self.asked, "question", self.engine_does("answer", "Yes.")),
            ("approve", lambda: gate(self.park_gone(self.start())), "gate", self.engine_does("approve")),
            ("send back", lambda: self.park_gone(self.to_verify()), "broken", self.engine_does("retry", to="implement")),
        ):
            with self.subTest(act):
                self.setUp()
                run = stop()
                self.assertIn(run.status, STOPPED)
                self.assertEqual(self.saved(run).reason_code, code)
                run = goes(self.saved(run))
                self.assertEqual((run.status, self.saved(run).reason_code), ("running", ""), run.reason)

    def engine_does(self, act, *args, **how):
        return lambda run: getattr(self.engine, act)(run, *args, **how)

    def test_hold_sets_the_code_aside_and_off_gives_it_back(self):
        run = self.park_gone(self.start())
        hold.hold(self.engine, ["hold", run.key, "Design is open"])
        hold.hold(self.engine, ["hold", run.key, "Still open"])
        self.assertEqual((self.saved(run).reason_code, self.saved(run).reason), (ON_HOLD, run.reason))
        hold.hold(self.engine, ["hold", "off", run.key])
        self.assertEqual((self.saved(run).reason_code, self.saved(run).code_before_hold, self.saved(run).reason), ("broken", "", run.reason))

    def test_a_new_stop_under_a_hold_shows_once_the_hold_ends(self):
        run = self.park_gone(self.start())
        hold.hold(self.engine, ["hold", run.key, "Design is open"])
        run = self.saved(run)
        self.engine._park(run, "The branches clash.", "conflict")
        self.engine.save(run)
        self.assertEqual((self.saved(run).reason_code, self.last(run, "parked")["reason_code"]), (ON_HOLD, "conflict"))
        hold.hold(self.engine, ["hold", "off", run.key])
        self.assertEqual(self.saved(run).reason_code, "conflict")

    def test_a_finished_run_on_hold_keeps_its_code_until_the_hold_ends(self):
        run = self.start()
        run.status, run.pr = "done", "https://example.test/pr/1"
        self.engine.save(run)
        hold.hold(self.engine, ["hold", run.key, "Design is open"])
        self.engine.save(self.saved(run))
        self.assertEqual((self.saved(run).status, self.saved(run).reason_code), ("done", ON_HOLD))
        hold.hold(self.engine, ["hold", "off", run.key])
        self.assertEqual((self.saved(run).status, self.saved(run).reason_code), ("done", ""))

    def test_the_events_of_a_stop_list_the_code(self):
        listed = {part.split("`")[1] for part in render().split("\n## ") if "`reason_code` | sometimes" in part}
        self.assertEqual(listed, {"parked", "waiting", "held", "files_held"})
        self.assertEqual({name for name, event in EVENTS.items() if "reason_code" in event.optional}, listed)


class Unknown(Case):
    """An unknown stop is the person's, whatever its text says."""

    claude = test_lead.Lead.claude

    def setUp(self):
        super().setUp()
        self.calls, self.tagged, self.reply = [], [], {"retry": True, "why": "It looks passing.", "answer": "", "suggest": "Yours."}
        self.tools.claude = self.claude

    def stopped(self, code, reason, step=None):
        run = self.start()
        self.engine._stopped(run, step or run.current, reason, code)
        self.engine.save(run)
        return run

    PASSING = {  # a stop each rule clears, and the step it clears it at
        rules.GONE: ("Agent ws-1 has gone, so tasks didn't finish.", None),
        rules.TIME: ("qa ran past its time limit. Look at agent ws-1.", {"id": "qa", "kind": "command"}),
        rules.GITHUB: ("open-pr failed: gh pr failed: HTTP 502: Bad Gateway", {"id": "open-pr", "kind": "draft_pr"}),
        rules.QUIET: ("Agent ws-1 showed nothing new for 30 minutes, x.", None),
    }

    def test_no_look_no_rule_and_no_resume_after_a_tick(self):
        for rule, (reason, step) in self.PASSING.items():
            with self.subTest(rule.name), mock.patch.object(lead, "resume_at", return_value=1.0):
                self.setUp()
                self.assertIs(rules.match(reason, "broken"), rule)
                run = self.stopped(UNKNOWN, reason, step)
                state_root().mkdir(parents=True, exist_ok=True)
                tick.tick(self.engine, ACTS)
                saved = self.engine.store.load(run.repo, run.key)
                self.assertEqual((saved.status, saved.reason, saved.reason_code, self.calls), ("parked", reason, UNKNOWN, []))
                self.assertFalse({"ruled", "lead_acted", "retried"} & {e["type"] for e in self.engine.store.history()})

    def test_the_same_stop_with_a_code_is_still_tried_again(self):
        for rule in self.PASSING:
            with self.subTest(rule.name):
                self.setUp()
                self.assertEqual(self.stopped("broken", *self.PASSING[rule]).status, "running")

    def test_the_lead_still_looks_at_a_stop_with_a_code(self):
        self.stopped("broken", "tasks failed: x")
        tick.ask_lead(self.engine, ACTS)
        self.assertEqual(len(self.calls), 1)

    def test_a_question_with_no_code_gets_no_look(self):
        run = self.start()
        (self.kept() / "ask.md").write_text("Ask: Which API?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        self.engine._wait(run, "tasks asks: Which API?", UNKNOWN)
        self.engine.save(run)
        tick.ask_lead(self.engine, ACTS)
        self.assertEqual((self.engine.store.load(run.repo, run.key).status, self.calls), ("waiting", []))

    def test_a_conflict_below_leaves_it(self):
        run = self.stopped(UNKNOWN, "It broke.")
        stacked_on_a_conflict(self, run)
        tick.restack_all(self.engine)
        saved = self.engine.store.load(run.repo, run.key)
        self.assertEqual((saved.status, saved.reason, saved.reason_code), ("parked", "It broke.", UNKNOWN))

    def test_a_hold_set_during_a_look_stands(self):
        run = self.stopped("broken", "tasks failed: x")
        found = tick.consult_lead(self.engine, ACTS)
        self.assertEqual(len(self.calls), 1)
        hold.hold(self.engine, ["hold", run.key, "Design is open"])
        before = self.engine.store.load(run.repo, run.key)
        tick.ask_lead(self.engine, ACTS, found)
        after = self.engine.store.load(run.repo, run.key)
        self.assertEqual((after.status, after.reason_code), ("parked", ON_HOLD))
        self.assertEqual(asdict(after), asdict(before))


class DiffRules(Case):
    building, built, finish = test_diff_rules.Rules.building, test_diff_rules.Rules.built, test_diff_rules.Rules.finish

    def test_a_gate_of_the_diff_rules_keeps_its_code_at_a_retry(self):
        run = self.built(test_diff_rules.rule())
        for again in (False, True):
            if again:
                self.engine._park(run, "The yes failed.", "broken")
                run = self.engine.retry(run)
            saved = self.engine.store.load("repo", "DE-1")
            self.assertEqual((saved.status, saved.reason_code), ("waiting", "rule"))
            waits = [e["reason_code"] for e in self.engine.store.events(run) if e["type"] == "waiting"]
            self.assertEqual(waits, ["rule"] * (1 + again))


class ProtectedEdit(test_protected_edit.Edits):
    def test_a_yes_that_gets_stuck_moves_the_code_from_rule_to_broken(self):
        self.assertEqual(self.ask().reason_code, "rule")
        with mock.patch.object(test_protected_edit.protected_edit, "_write", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.yes()
        self.assertEqual(self.now_run().reason_code, "rule")
        self.put(test_protected_edit.SETTINGS, "mine\n")
        self.assertEqual(self.yes()[0], 1)
        run = self.now_run()
        self.assertEqual((run.status, "holds neither" in run.reason, run.reason_code), ("waiting", True, "broken"))


class Clash(test_plan_clash.Clashes):
    def test_a_clash_of_plans_holds_with_a_code_and_a_settled_one_has_none(self):
        self.clashing()
        run = self.load()
        self.assertEqual((run.status, bool(run.held), run.reason_code), ("running", True, "clash"))
        self.says()
        self.look()
        run = self.load()
        self.assertEqual((run.held, run.reason_code), ("", "" if run.status == "running" else "clash"))


class Notes(test_note.Noted):
    def test_a_note_that_stops_a_run_puts_it_on_hold(self):
        self.to_implement()
        run = self.leave("--stop", "--no-done-line")
        self.assertEqual((run.status, run.reason_code, bool(run.hold_reason)), ("parked", ON_HOLD, True))
        self.assertEqual([e for e in self.engine.store.events(run) if e["type"] == "parked"][-1]["reason_code"], ON_HOLD)

    def test_a_note_cut_short_has_its_code_in_the_save_of_its_text(self):
        self.to_implement()
        with mock.patch.object(Engine, "_send_back", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.leave("--done-line", "1", test_note.NEW)
        run = self.load()
        self.assertEqual((run.status, "cut short" in run.reason, run.reason_code), ("parked", True, ON_HOLD))

    def test_a_note_gives_a_stopped_run_its_code_back_with_its_text(self):
        """The send-back saves the run where it takes the hidden tests out, which here works only the second time."""
        stopped = self.park_gone(self.to_implement())
        stopped.hidden_laid = ["tests/test_lock.py"]
        self.engine.save(stopped)
        with mock.patch.object(self.tools, "unlay", side_effect=[ToolError("locked"), []]), mock.patch.object(Engine, "_set_aside", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.leave("--done-line", "1", test_note.NEW)
        run = self.load()
        self.assertEqual((run.hidden_laid, run.status, run.reason, run.reason_code), ([], "parked", stopped.reason, "broken"))

    def test_a_note_leaves_no_code_on_a_run_that_goes_on(self):
        run = self.engine._send_back(self.to_implement(), "", "acceptance-tests", stopped=True, go=False)
        self.throttle.held = "Week at 95%."
        self.engine.advance(run)
        self.assertEqual(self.load().reason_code, "usage")
        self.throttle.held = ""
        run = self.leave("--done-line", "1", test_note.NEW)
        self.assertEqual((run.status, run.current["id"], run.held, run.reason_code), ("running", "acceptance-tests", "", ""))


class GitHub(Case):
    def test_the_hourly_limit_holds_with_a_code_and_lifts_with_none(self):
        run = self.start()
        with mock.patch.object(self.engine, "_agent", side_effect=Limited("used up")):
            run = self.engine.advance(run)
        saved = self.engine.store.load(run.repo, run.key)
        self.assertEqual((saved.status, bool(saved.held), saved.reason_code), ("running", True, "github"))
        self.engine._end_github_wait(run)
        self.engine.save(run)
        self.assertEqual((run.held, self.engine.store.load(run.repo, run.key).reason_code), ("", ""))


class Files(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name))

    def made(self, **fields):
        return Run("r", "7", "/x", "main", {"name": "ticket", "steps": []}, **fields)

    def file(self):
        return self.store.root / "runs/r--7.json"

    def test_a_saved_run_loads_with_the_same_code_and_text(self):
        """Round trip, over seeded made-up runs."""
        pick = random.Random(1212)
        for turn in range(300):
            stopped = pick.random() < 0.7
            code, text = pick.choice(list(CODES)), "".join(pick.choices("aé \n`\"\\{}", k=pick.randint(0, 30)))
            run = self.made(status=pick.choice(STOPPED) if stopped else "running", reason=text, held="" if stopped else text or "x", reason_code=code, hold_reason="Mine." if stopped and code == ON_HOLD else "", code_before_hold=pick.choice(list(CODES)) if code == ON_HOLD else "")
            with self.subTest(turn=turn, code=code):
                self.store.save(run)
                found = self.store.load("r", "7")
                self.assertEqual((found.reason_code, found.reason, found.held, found.code_before_hold), (code, run.reason, run.held, run.code_before_hold))
                self.assertEqual(asdict(found), asdict(run))

    def test_a_stopped_run_always_has_a_code_and_one_that_goes_on_never_does(self):
        """The rule holds after a save, whatever the fields were."""
        pick = random.Random(1212)
        for turn in range(300):
            status = pick.choice(["parked", "waiting", "running", "done"])
            run = self.made()
            run.status, run.reason_code, run.code_before_hold = status, pick.choice([*CODES, *BAD]), pick.choice([*CODES, ""])
            self.store.save(run)
            with self.subTest(turn=turn, status=status):
                found = json.loads(self.file().read_text(encoding="utf-8"))
                self.assertEqual(found["reason_code"] in CODES, status in STOPPED)
                self.assertTrue(found["reason_code"] == ON_HOLD or found["code_before_hold"] == "")

    def test_an_old_stopped_run_loads_as_unknown_each_time_and_nothing_is_written(self):
        for bad in ("missing", *BAD):
            for status in STOPPED:
                with self.subTest(bad=bad, status=status):
                    data = asdict(self.made(status=status, reason="Agent a has gone, so x.")) | {"format": 1, "reason_code": bad}
                    if bad == "missing":
                        del data["reason_code"], data["code_before_hold"]
                    self.file().parent.mkdir(exist_ok=True)
                    self.file().write_text(json.dumps(data), encoding="utf-8")
                    before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in self.store.root.rglob("*") if path.is_file()}
                    first, second = self.store.load("r", "7"), self.store.load("r", "7")
                    self.assertEqual((first.reason_code, first.reason, first.status), (UNKNOWN, "Agent a has gone, so x.", status))
                    self.assertEqual(asdict(first), asdict(second))
                    self.assertEqual({path: (path.read_bytes(), path.stat().st_mtime_ns) for path in self.store.root.rglob("*") if path.is_file()}, before)
                    self.assertEqual(run_from(json.dumps(data), self.file()).reason_code, UNKNOWN)


class Readers(unittest.TestCase):
    def test_the_figures_are_the_same_with_and_without_the_codes(self):
        plain = [*log(False), *({"at": f"2026-10-27T0{n}:00:00Z", "repo": "r", "key": "1", "type": kind, "reason": "Agent a has gone, so x."} for n, kind in enumerate(("parked", "waiting", "held", "files_held")))]
        codes = [e | {"reason_code": "broken"} if e["type"] in ("parked", "waiting", "held", "files_held") else e for e in plain]
        self.assertNotEqual(plain, codes)
        self.assertEqual((json.dumps(stats_data(codes)), figures(codes)), (json.dumps(stats_data(plain)), figures(plain)))

    def test_the_page_lists_the_codes_as_the_code_does(self):
        page = (DOCS / "run-files.md").read_text(encoding="utf-8").split("## The reason code of a stop\n")[1].split("\n## ")[0]
        self.assertEqual(dict(re.findall(r"^\| `([a-z-]+)` \| (.+) \|$", page, re.M)), CODES)


if __name__ == "__main__":
    unittest.main()
