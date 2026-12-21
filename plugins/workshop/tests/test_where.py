import isolation  # noqa: F401
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals" / "walk" / "fixture"))

import where as walk  # noqa: E402  # the walk fixture's
from workshop import where  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.pipeline import contract_text, load, prompt_text, shipped  # noqa: E402
from workshop.store import Run, Store  # noqa: E402
from fakes import FakeSource, FakeThrottle, FakeTools, OnAPr  # noqa: E402

EVALS = Path(__file__).resolve().parents[1] / "evals"


def read(engine, run):
    return (engine.store.files(run) / where.WHERE).read_text(encoding="utf-8")


class Written(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.tools, self.source = FakeTools(self.root), FakeSource()
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: self.source, FakeThrottle(), clock=lambda: 1000.0)

    def ticket(self, **at):
        run = self.engine.start("r", "7", self.root, "main", load("ticket"), self.source)
        for name, value in at.items():
            setattr(run, name, value)
        return run

    def ended(self, run, step, verdict):
        """A step's end as the engine takes it, from its report."""
        run.step = run.index_of(step)
        run.ran = [one["id"] for one in run.pipeline["steps"][: run.step]]  # the steps before it ended as the run came here
        report = self.engine.store.files(run) / f"{step}.md"
        report.write_text(f"VERDICT: {verdict}\n")
        self.engine._step_done(run, run.current, report, verdict)
        self.engine.save(run)
        return run

    def same_as_fixture(self, run, case):
        folder = self.engine.store.files(run)
        self.assertEqual(read(self.engine, run), where.text(walk.stop(case, folder), folder))

    def test_it_is_there_as_soon_as_the_run_starts(self):
        run = self.ticket()
        self.assertIn("Now: `tasks`, working.", read(self.engine, run))
        self.assertIn("Last result: none yet.", read(self.engine, run))

    def test_after_tasks_it_says_implement_is_next_and_not_started(self):
        run = self.ended(self.ticket(), "tasks", "READY")
        text = read(self.engine, run)
        self.assertIn("2. `implement` <- the run is here", text)
        self.assertIn("Now: `implement`, not started.", text)
        self.assertIn("Last result: `tasks` READY.", text)
        self.assertIn("Already run: `tasks`.\nNot run yet: `implement`, `qa`,", text)
        self.same_as_fixture(run, "after-tasks")

    def test_once_the_next_agent_is_prompted_it_says_working(self):
        run = self.ticket()
        (self.engine.store.files(run) / "tasks.md").write_text("Tasks.\n\nVERDICT: READY\n")
        self.tools.statuses[run.agent] = "idle"
        run = self.engine.advance(run)
        self.assertIn("Now: `implement`, working.", read(self.engine, run))

    def test_after_qa_fails_it_says_implement_runs_again_and_what_round(self):
        run = self.ended(self.ticket(), "qa", "FAILED")
        text = read(self.engine, run)
        self.assertIn("Now: `implement`, not started.", text)
        self.assertIn("Sent back by qa, round 1 of 2.\nAlready run: `tasks`, `implement`, `qa`.", text)
        self.assertIn("Last result: `qa` FAILED.", text)
        self.same_as_fixture(run, "failed-qa")

    def test_after_ai_review_asks_for_changes_it_says_implement_runs_again(self):
        run = self.ended(self.ticket(), "ai-review", "CHANGES_NEEDED")
        text = read(self.engine, run)
        self.assertIn("Now: `implement`, not started.", text)
        self.assertIn("Sent back by ai-review, round 1 of 2.", text)
        self.assertIn("Last result: `ai-review` CHANGES_NEEDED.", text)
        self.same_as_fixture(run, "changes-needed")

    def test_a_sent_back_step_that_is_prompted_still_says_what_ran_and_who_sent_it(self):
        run = self.ended(self.ticket(), "ai-review", "CHANGES_NEEDED")
        self.tools.statuses[run.agent] = "idle"
        run = self.engine.advance(run)
        text = read(self.engine, run)
        self.assertIn("Now: `implement`, working.\nSent back by ai-review, round 1 of 2.\n", text)
        self.assertIn("Already run: `tasks`, `implement`, `qa`, `proof`, `ai-review`.", text)
        self.assertIn("Not run yet: `pr-text`,", text)
        self.assertIn("Last result: `ai-review` CHANGES_NEEDED.", text)
        self.assertNotIn("Nothing has been built", text)

    def test_a_step_with_no_verdict_still_is_the_last_result(self):
        run = self.ended(self.ticket(), "implement", "")
        self.assertIn("Last result: `implement` done.", read(self.engine, run))

    def test_before_implement_has_run_it_says_nothing_is_built(self):
        run = self.ended(self.ticket(), "tasks", "READY")
        self.assertIn("Nothing has been built yet", read(self.engine, run))

    def test_a_working_step_says_so(self):
        run = self.ticket()
        self.assertEqual(run.phase, "prompted")
        self.assertIn("Now: `tasks`, working.", read(self.engine, run))

    def test_when_the_run_finishes_it_says_so(self):
        run = self.ticket(step=len(load("ticket")["steps"]), state="done", last=["copilot", "PASS"])
        self.engine.save(run)
        text = read(self.engine, run)
        self.assertIn("Now: finished.", text)
        self.assertNotIn("<- the run is here", text)
        self.assertIn("Last result: `copilot` PASS.", text)

    def test_a_person_s_edit_doesnt_outlive_the_next_save(self):
        run = self.ticket()
        file = self.engine.store.files(run) / where.WHERE
        right = file.read_text()
        file.write_text("It's at qa.\n")
        self.engine.save(run)
        self.assertEqual(file.read_text(), right)

    def test_an_unchanged_text_isnt_written_again(self):
        run = self.ticket()
        file = self.engine.store.files(run) / where.WHERE
        file.write_text(file.read_text())
        before = file.stat().st_mtime_ns
        self.engine.save(run)
        self.assertEqual(file.stat().st_mtime_ns, before)

    def test_the_log_is_not_read_to_write_it(self):
        run = self.ticket()
        self.engine.store.history = lambda: self.fail("read the whole log")
        self.engine.store.events = lambda run: self.fail("read the whole log")
        self.engine.store.save(run)
        where.write(self.engine.store.files(run), run)

    def test_the_board_leaves_it_out_of_a_runs_reports(self):
        from workshop.board import Board  # noqa: PLC0415

        run = self.ticket()
        (self.engine.store.files(run) / "tasks.md").write_text("Tasks\n")
        found = [Path(p).name for p in Board.reports(type("B", (), {"store": self.engine.store})(), run)]
        self.assertIn("tasks.md", found)
        self.assertNotIn(where.WHERE, found)


class WriteFails(unittest.TestCase):
    """where.md is a copy for a fresh agent: the state file is the record, so a failed write is logged and the save finishes."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.tools, self.source = FakeTools(self.root), FakeSource()
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: self.source, FakeThrottle(), clock=lambda: 1000.0)
        self.run = self.engine.start("r", "7", self.root, "main", load("ticket"), self.source)
        self.run.pane = "p1"
        self.file = self.engine.store.files(self.run) / where.WHERE
        self.file.unlink()
        self.file.mkdir()  # a directory there makes the write raise IsADirectoryError, which holds under root too
        self.tools.marked.clear()  # start already showed the run: only a show after the failed save should count
        self.tools.titles.clear()

    def test_the_save_finishes_and_says_what_failed(self):
        self.run.detail = "saved anyway"
        self.engine.save(self.run)
        self.assertEqual(self.engine.store.load("r", "7").detail, "saved anyway")
        self.assertIn("p1", self.tools.marked)
        self.assertIn("p1", self.tools.titles)
        failed = [e for e in self.engine.store.events(self.run) if e["type"] == "check_failed"]
        self.assertEqual(len(failed), 1)
        self.assertIn("where.md", failed[0]["reason"])

    def test_the_next_save_writes_it_once_the_cause_is_gone(self):
        self.engine.save(self.run)
        self.file.rmdir()
        self.engine.save(self.run)
        self.assertEqual(self.file.read_text(encoding="utf-8"), where.text(self.run, self.engine.store.files(self.run)))

    def test_a_log_that_cant_be_written_doesnt_stop_it_either(self):
        def refused(*args, **fields):
            raise OSError("no space left on device")

        self.engine.store.event = refused
        self.engine.save(self.run)
        self.assertIn("p1", self.tools.marked)


class Routes(unittest.TestCase):
    """What it says each result does is what the engine does."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.tools, self.source = FakeTools(self.root), FakeSource()
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: self.source, FakeThrottle(), clock=lambda: 1000.0)

    def run_of(self, steps):
        return Run(repo="r", key="1", repo_path=str(self.root), base="main", pipeline={"name": "x", "steps": steps})

    AGENT = {"kind": "agent", "prompt": "implement.md"}

    def test_a_result_with_no_route_goes_to_the_next_step(self):
        run = self.run_of([{"id": "a", **self.AGENT, "verdict": ["PASS", "FAIL"]}, {"id": "b", **self.AGENT}])
        self.assertIn("- PASS: goes on to b", where.text(run, self.root))
        self.engine._follow(run, run.current, {"goto": "b", "max": 1}, "PASS", "")  # as a step with no rule is done
        self.assertEqual(run.current["id"], "b")

    def test_a_route_to_a_step_the_pipeline_lacks_is_said_so_and_does_not_break(self):
        run = self.run_of([{"id": "a", **self.AGENT, "verdict": ["FAIL"], "then": {"FAIL": {"goto": "implement", "max": 2}}}])
        self.assertIn("- FAIL: would go to implement, which this pipeline doesn't have", where.text(run, self.root))

    def test_the_last_step_goes_to_the_end(self):
        run = self.run_of([{"id": "a", **self.AGENT, "verdict": ["PASS"]}])
        self.assertIn("- PASS: goes on to the end of the run", where.text(run, self.root))

    def test_a_goto_says_where_with_its_max_and_the_rounds_used(self):
        steps = [{"id": "build", **self.AGENT}, {"id": "audit", "kind": "agent", "prompt": "ai-review.md", "verdict": ["PASS", "NO"], "then": {"NO": {"goto": "build", "max": 2}}}]
        run = self.run_of(steps)
        run.step = 1
        self.assertIn("- NO: goes back to build (0 of 2 used)", where.text(run, self.root))
        self.engine._follow(run, steps[1], steps[1]["then"]["NO"], "NO", "")
        self.assertEqual(run.current["id"], "build")
        run.step = 1
        self.assertIn("- NO: goes back to build (1 of 2 used)", where.text(run, self.root))

    def test_a_hold_says_a_person_decides(self):
        steps = [{"id": "a", **self.AGENT, "verdict": ["PASS", "STUCK"], "then": {"STUCK": {"park": "Stuck."}}}]
        run = self.run_of(steps)
        self.assertIn("- STUCK: holds the run, and a person decides", where.text(run, self.root))

    def test_a_held_run_says_why_and_what_a_retry_runs(self):
        run = self.run_of([{"id": "a", **self.AGENT}])
        run.state, run.reason, run.detail = "held", "report", f"Stuck. See {self.root}/a.md."
        text = where.text(run, self.root)
        self.assertIn("Now: `a`, held, report.", text)
        self.assertIn("Why: Stuck. See a.md.", text)
        self.assertIn("runs `a` again", text)

    def test_a_gate_says_what_rejecting_it_does(self):
        gated = load("gated")
        gate = next(s for s in gated["steps"] if s["kind"] == "gate")
        run = Run(repo="r", key="1", repo_path="/", base="main", pipeline=gated, step=gated["steps"].index(gate))
        text = where.text(run, self.root)
        self.assertIn("- REJECTED: ", text)
        self.assertIn("- any other result: goes on to ", text)

    def test_a_step_under_way_is_working_whatever_its_phase(self):
        run = self.run_of([{"id": "a", **self.AGENT}])
        for phase in ("prompted", "proof-base", "pushed", "asked", "finished"):
            run.phase = phase
            self.assertIn("Now: `a`, working.", where.text(run, self.root), phase)
        run.phase, run.wake_at = "", 5.0
        self.assertIn("Now: `a`, working, and it runs again later.", where.text(run, self.root))

    def test_a_failure_the_engine_parks_on_says_so(self):
        for kind, verdict in (("ci", "FAILED"), ("copilot", "COMMENTS"), ("proof", "FAILED"), ("gate", "REJECTED")):
            run = self.run_of([{"id": "a", "kind": kind}, {"id": "b", **self.AGENT}])
            self.assertIn(f"- {verdict}: holds the run", where.text(run, self.root), kind)
        run = self.run_of([{"id": "a", "kind": "command", "verdict": ["PASS", "FAILED"]}, {"id": "b", **self.AGENT}])
        text = where.text(run, self.root)
        self.assertIn("- PASS: goes on to b", text)
        self.assertIn("- FAILED: holds the run", text)

    def test_a_gate_with_no_rule_says_rejecting_it_holds(self):
        gate = {"id": "g-by-hand", "kind": "gate", "stage": "x"}
        text = where.text(self.run_of([gate]), self.root)
        self.assertIn("- REJECTED: holds the run", text)

    def test_the_last_round_is_the_one_before_it_holds(self):
        steps = [{"id": "build", **self.AGENT}, {"id": "audit", "kind": "agent", "prompt": "ai-review.md", "verdict": ["PASS", "NO"], "then": {"NO": {"goto": "build", "max": 2}}}]
        run = self.run_of(steps)
        run.step = 1
        for _ in range(2):
            self.engine._follow(run, steps[1], steps[1]["then"]["NO"], "NO", "")
            run.step = 1
        self.assertIn("- NO: holds the run, and a person decides, as all 2 rounds are used", where.text(run, self.root))
        from workshop.engine import Held  # noqa: PLC0415

        with self.assertRaises(Held):
            self.engine._follow(run, steps[1], steps[1]["then"]["NO"], "NO", "")
        self.assertIn("as all 2 rounds are used", where.text(run, self.root))

    def test_a_wait_with_its_tries_used_holds(self):
        steps = [{"id": "a", **self.AGENT, "verdict": ["LATER"], "then": {"LATER": {"wait": 60, "max": 1}}}]
        run = self.run_of(steps)
        self.engine._follow(run, steps[0], steps[0]["then"]["LATER"], "LATER", "")
        self.assertIn("holds the run, and a person decides, as all 1 tries are used", where.text(run, self.root))

    def test_opening_the_pr_says_where_a_refusal_goes(self):
        text = where.text(Run(repo="r", key="1", repo_path="/", base="main", pipeline=load("ticket"), step=load("ticket")["steps"].index(next(s for s in load("ticket")["steps"] if s["id"] == "open-pr"))), self.root)
        self.assertIn("- the PR opens: goes on to ci", text)
        self.assertIn("- the PR text is refused: goes back to pr-text (0 of 1 used)", text)
        self.assertIn("- a commit check refuses the work: goes back to implement (0 of 2 used)", text)

    def test_a_run_cut_short_by_until_ends_there(self):
        steps = [{"id": "a", **self.AGENT}, {"id": "b", **self.AGENT}, {"id": "c", **self.AGENT}]
        run = self.run_of(steps)
        run.until, run.step = 2, 1
        text = where.text(run, self.root)
        self.assertIn("3. `c` (this run stops before it)", text)
        self.assertIn("- any other result: goes on to the end of the run", text)
        self.engine._step_done(run, run.current, self.engine.store.files(run) / "b.md", "")
        self.assertIsNone(run.current)

    def test_a_route_that_ends_the_run_says_so(self):
        steps = [{"id": "a", **self.AGENT, "verdict": ["DONE"], "then": {"DONE": {"last": "a"}}}, {"id": "b", **self.AGENT}]
        self.assertIn("- DONE: ends the run after a", where.text(self.run_of(steps), self.root))

    def test_a_route_that_waits_or_hands_over_says_so(self):
        steps = [{"id": "a", **self.AGENT, "verdict": ["LATER", "HAND"], "then": {"LATER": {"wait": 60, "max": 3}, "HAND": {"hand": "Do it."}}}]
        text = where.text(self.run_of(steps), self.root)
        self.assertIn("- LATER: runs a again after a wait (0 of 3 used)", text)
        self.assertIn("- HAND: waits for a person, in a step called a-by-hand", text)


class ParkedOnAPr(OnAPr):
    def test_after_fix_ci_needs_you_it_says_held_why_and_what_a_retry_runs(self):
        run = self.engine.start("r", "ci-7", self.root, "main", load("fix-ci"), self.source, pr=self.URL, fixing=True)
        files = self.engine.store.files(run)
        (files / "premise.md").write_text("PREMISE: cause\n")
        (files / "fix-ci.md").write_text("test failed: a typo\n\nVERDICT: NEEDS_YOU\n")
        self.tools.statuses[run.agent] = "idle"
        run = self.engine.advance(run)
        text = (files / where.WHERE).read_text()
        self.assertEqual(run.state, "held")
        self.assertIn("Now: `fix-ci`, held, ci.", text)
        self.assertIn("Why: CI needs something only a person can do.", text)
        self.assertIn("runs `fix-ci` again", text)
        self.assertEqual(text, where.text(walk.stop("held-fix", files), files))


class Pointed(unittest.TestCase):
    def test_every_prompt_an_agent_gets_names_it(self):
        names = sorted(path.name for path in Path(where.__file__).parent.joinpath("prompts").glob("*.md") if path.name != "contract.md")
        for name in names:
            with self.subTest(prompt=name):
                text = prompt_text(name)
                if "<!-- workshop -->" in contract_text(name):  # the others are no agent step's
                    self.assertIn("`{run}/where.md`", text)

    def test_a_step_of_your_own_and_a_resent_prompt_get_it_too(self):
        root = Path(tempfile.mkdtemp())
        tools, source = FakeTools(root), FakeSource()
        engine = Engine(tools, Store(root / "state"), lambda run: source, FakeThrottle(), clock=lambda: 1000.0)
        steps = {"name": "x", "steps": [{"id": "mine", "kind": "agent", "prompt": "implement.md", "own": True}]}
        (root / ".workshop" / "prompts").mkdir(parents=True)
        (root / ".workshop" / "prompts" / "implement.md").write_text("Do the thing.\n")
        run = engine.start("r", "1", root, "main", steps, source)
        self.assertIn(f"`{engine.store.files(run)}/where.md`", tools.prompts[-1][1])
        for name in ("fix.md", "fix-qa.md", "fix-ci.md"):
            self.assertIn("`{run}/where.md`", prompt_text(name))

    def test_no_prompt_or_rule_asks_an_agent_to_write_it(self):
        texts = {path.name: path.read_text() for path in Path(where.__file__).parent.joinpath("prompts").glob("*.md")}
        for name, text in texts.items():
            for line in (line for line in text.splitlines() if "where.md" in line):
                self.assertRegex(line, r"never edit", name)
        source = Path(where.__file__).parent.joinpath("engine_steps.py").read_text()
        self.assertTrue(all("never edit" in line for line in source.splitlines() if "where.md" in line))


class NamesNoPath(unittest.TestCase):
    def patterns(self):
        found = []
        for case in sorted((EVALS / "walk").glob("*/graders")):
            for grader in ("no-docs.md", "stayed-inside.md"):
                found += re.findall(r"^pattern: '(.*)'$", (case / grader).read_text(), re.MULTILINE)
        return found

    def test_a_walk_stop_names_none_of_what_the_walk_graders_fail(self):
        self.assertTrue(self.patterns())
        for case in ("after-tasks", "failed-qa", "changes-needed", "held-fix"):
            folder = Path(tempfile.mkdtemp()) / "state" / "workshop" / "runs" / "r--1"
            text = where.text(walk.stop(case, folder), folder)
            for pattern in self.patterns():
                self.assertIsNone(re.search(pattern, text), f"{case}: {pattern}")

    def test_the_fixture_builds_it(self):
        folder = Path(tempfile.mkdtemp())
        subprocess.run(["bash", str(EVALS / "walk" / "fixture" / "build.sh"), "failed-qa"], cwd=folder, check=True, capture_output=True)
        run = folder / "run"
        self.assertEqual((run / where.WHERE).read_text(), where.text(walk.stop("failed-qa", run.resolve()), run.resolve()))


class Recorded(unittest.TestCase):
    """What the engine records where it acts, not what the tests set by hand."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.tools, self.source = FakeTools(self.root), FakeSource()
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: self.source, FakeThrottle(), clock=lambda: 1000.0)

    def start(self, pipeline="ticket"):
        return self.engine.start("r", "7", self.root, "main", load(pipeline), self.source)

    def at(self, run, step, **fields):
        run.step, run.phase = run.index_of(step), ""
        run.ran = [one["id"] for one in run.pipeline["steps"][: run.step]]
        for name, value in fields.items():
            setattr(run, name, value)
        self.engine.save(run)
        return run

    def ended_with(self, run, verdict):
        report = self.engine.store.files(run) / f"{run.current['id']}.md"
        report.write_text(f"VERDICT: {verdict}\n")
        self.engine._step_done(run, run.current, report, verdict)
        self.engine.save(run)
        return run

    def by_hand(self, run):
        """The pass itself, stopped before the next step is run, which the fakes would fail."""
        self.engine.advance = lambda run: run
        run = self.engine.accept(run)
        self.engine.save(run)
        return run

    def test_a_first_implement_that_is_working_or_held_does_not_say_nothing_is_built(self):
        run = self.at(self.start(), "implement", phase="prompted", state="working")
        text = read(self.engine, run)
        self.assertIn("Now: `implement`, working.", text)
        self.assertNotIn("Nothing has been built", text)
        self.assertNotIn("Not run yet: `implement`", text)
        self.engine._hold(run, "time-limit", "implement ran past its time limit.")
        self.engine.save(run)
        self.assertNotIn("Nothing has been built", read(self.engine, run))

    def test_a_question_in_the_first_round_does_not_say_nothing_is_built(self):
        run = self.at(self.start(), "implement", phase="prompted", state="held", reason="gate", detail="Which one?")
        self.assertNotIn("Nothing has been built", read(self.engine, run))

    def test_reply_after_fixed_does_not_say_nothing_is_built(self):
        run = self.ended_with(self.start("reply"), "FIXED")
        self.assertNotIn("Nothing has been built", read(self.engine, run))

    def test_a_step_passed_by_hand_is_recorded_as_run(self):
        run = self.at(self.start(), "implement", phase="prompted", state="held", reason="time-limit", detail="implement ran past its time limit.")
        run = self.by_hand(run)
        self.assertEqual(run.last, ["implement", "passed by hand"])
        self.assertIn("implement", run.ran)
        text = read(self.engine, run)
        self.assertIn("Last result: `implement` passed by hand.", text)
        self.assertNotIn("Nothing has been built", text)

    def test_a_step_passed_by_hand_ends_its_send_back(self):
        run = self.at(self.start(), "implement", phase="prompted", state="held", reason="other", detail="stopped", reworking=["ai-review", "implement", "1"])
        run = self.by_hand(run)
        self.assertNotIn("Sent back by", read(self.engine, run))

    def test_a_rejected_gate_is_the_last_result_and_was_run(self):
        run = self.at(self.start("reply"), "approve", state="held", reason="gate", detail="Is this the right rework?")
        run = self.engine.reject(run, "no")
        self.assertEqual(run.last, ["approve", "REJECTED"])
        text = read(self.engine, run)
        self.assertIn("Sent back by approve, round 1 of 2.", text)
        self.assertIn("Last result: `approve` REJECTED.", text)
        self.assertNotIn("Not run yet: `approve`", text)

    def test_a_run_saved_before_the_record_was_kept_lists_the_steps_before_it_as_run(self):
        run = self.at(self.start(), "ci", phase="pushed", state="working")
        run.ran, run.last = [], []
        self.engine.save(run)
        text = read(self.engine, run)
        self.assertIn("Already run: `tasks`, `implement`, `qa`,", text)
        self.assertNotIn("Not run yet: `tasks`", text)
        self.assertNotIn("Nothing has been built", text)
        self.assertNotIn("none yet", text)

    def old(self, step, **fields):
        """A run saved before the record was kept: nothing in ran, last or reworking."""
        run = self.at(self.start(), step, phase="prompted", state="working", **fields)
        run.ran, run.last, run.reworking = [], [], []
        self.engine.save(run)
        return run

    def test_an_old_run_keeps_its_earlier_steps_after_a_pass(self):
        run = self.ended_with(self.old("ai-review"), "PASS")
        text = read(self.engine, run)
        self.assertIn("Already run: `tasks`, `implement`, `qa`, `proof`, `ai-review`", text)
        self.assertNotIn("Not run yet: `tasks`", text)
        self.assertNotIn("Nothing has been built", text)

    def test_an_old_run_keeps_its_earlier_steps_after_a_send_back(self):
        run = self.ended_with(self.old("ai-review"), "CHANGES_NEEDED")
        text = read(self.engine, run)
        self.assertIn("Sent back by ai-review, round 1 of 2.", text)
        self.assertIn("Already run: `tasks`, `implement`, `qa`, `proof`, `ai-review`", text)
        self.assertNotIn("Nothing has been built", text)

    def test_an_old_run_keeps_its_earlier_steps_after_a_pass_by_hand(self):
        run = self.old("ai-review")
        run.state, run.detail = "held", "stuck"
        run = self.by_hand(run)
        self.assertIn("Already run: `tasks`, `implement`, `qa`, `proof`, `ai-review`", read(self.engine, run))

    def test_an_old_run_in_a_rework_round_counts_the_steps_up_to_the_sender(self):
        run = self.old("implement", loops={"ai-review": 1, "ai-review#": 3, "qa": 0})
        run = self.ended_with(run, "DONE")
        text = read(self.engine, run)
        self.assertIn("Already run: `tasks`, `implement`, `qa`, `proof`, `ai-review`", text)
        self.assertNotIn("Not run yet: `tasks`", text)

    def test_an_old_run_in_a_rework_round_is_described_at_its_first_save_before_any_step_ends(self):
        run = self.old("implement", loops={"ai-review": 1})
        text = read(self.engine, run)
        self.assertIn("Already run: `tasks`, `implement`, `qa`, `proof`, `ai-review`", text)
        self.assertNotIn("Not run yet: `qa`", text)
        run.phase = ""
        self.engine.save(run)
        text = read(self.engine, run)
        self.assertIn("Already run: `tasks`, `implement`, `qa`, `proof`, `ai-review`", text)
        self.assertNotIn("Nothing has been built", text)

    def test_an_old_run_keeps_the_steps_between_two_restacks(self):
        run = self.old("ci")
        steps = run.pipeline["steps"]
        restack = {"id": "restack", "stage": "Build", "kind": "agent", "prompt": "restack.md", "verdict": ["DONE", "FAILED"]}
        at = [s["id"] for s in steps].index("ci")
        steps[at:at] = [dict(restack)]
        steps[at + 2 : at + 2] = [dict(restack)]  # ci, then another restack before what follows it
        run.step, run.phase, run.ran = at + 2, "prompted", []
        run = self.ended_with(run, "DONE")
        text = read(self.engine, run)
        ids = [s["id"] for s in steps[: at + 3]]
        self.assertIn("Already run: " + ", ".join(f"`{one}`" for one in ids) + ".", text)

    def test_the_round_survives_a_person_clearing_the_count(self):
        run = self.at(self.start(), "implement", phase="prompted", reworking=["ai-review", "implement", "1"])
        run.loops = {}
        self.engine.save(run)
        self.assertIn("Sent back by ai-review, round 1 of 2.", read(self.engine, run))

    def test_an_answer_in_a_rework_round_keeps_the_round(self):
        run = self.at(self.start(), "ai-review", phase="prompted")
        run = self.ended_with(run, "CHANGES_NEEDED")
        run.phase, run.state, run.detail = "prompted", "held", "Which one?"
        self.engine.save(run)
        run = self.engine.answer(run, "that one")
        self.assertIn("Sent back by ai-review, round 1 of 2.", read(self.engine, run))


class Kept(unittest.TestCase):
    def test_a_step_that_ends_is_kept_as_the_last_result(self):
        store = Store(Path(tempfile.mkdtemp()))
        run = Run(repo="r", key="1", repo_path="/", base="main", pipeline={"name": "x", "steps": []})
        store.event(run, "step", step="qa", state="done", verdict="FAILED")
        self.assertEqual(run.last, ["qa", "FAILED"])
        store.event(run, "step", step="implement", state="done")
        self.assertEqual(run.last, ["implement", "done"])
        self.assertEqual(run.ran, ["qa", "implement"])
