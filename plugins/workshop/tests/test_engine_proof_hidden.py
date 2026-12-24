import isolation  # noqa: F401
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import hidden  # noqa: E402
from workshop.board import Board  # noqa: E402
from workshop.pipeline import expand, validate  # noqa: E402
from fakes import Case  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.sources import Ticket  # noqa: E402
from test_engine_proof import REVIEW, TEST, built, left_as_it_is  # noqa: E402

TASKS = "# Plan\n\n## Done when\n\n- A locked account is refused.\n- It stays locked.\n- The message reads well.\n\nBug: no\nVERDICT: READY\n"
CODE = "    assert login('sam', 'wrong').refused_for_good"
ENTRIES = [
    {"line": 1, "files": ["tests/test_lock.py"], "test": "tests/test_lock.py::test_locks"},
    {"line": 2, "files": ["tests/test_stays.py"], "test": "tests/test_stays.py::test_stays"},
    {"line": 3, "reason": "Only a person can judge wording."},
]
STEPS = ["tasks", "acceptance-tests", "implement", "proof", "ai-review"]


class Hidden(Case):
    def to_implement(self, steps=STEPS, commands={"test": 'pytest "$TEST"'}, entries=ENTRIES, bug="no", **kwargs):
        pipeline = validate(expand({"steps": [s for s in steps]}, "x"))
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source, commands=commands, **kwargs)
        run = self.finish_agent(run, run.step_agent or run.agent, "tasks", TASKS.replace("Bug: no", f"Bug: {bug}"))
        if "acceptance-tests" in steps:
            self.write_tests(entries)
            run = self.finish_agent(run, run.step_agent, "acceptance-tests", "VERDICT: READY\n")
        return run

    def write_tests(self, entries):
        folder = self.kept() / "hidden-tests"
        (folder / "tree" / "tests").mkdir(parents=True, exist_ok=True)
        for name in ("test_lock.py", "test_stays.py"):
            (folder / "tree" / "tests" / name).write_text(f"def test_it():\n{CODE}\n", encoding="utf-8")
        (folder / "manifest.json").write_text(json.dumps({"lines": entries}), encoding="utf-8")

    def build(self, run, report=None):
        return self.finish_agent(run, run.step_agent or run.agent, "implement", built() if report is None else report)

    def to_proof(self, **kwargs):
        return self.build(self.to_implement(**kwargs))

    def ran(self, run, side, code, output="ran"):
        log, finished = (hidden.command_file(self.kept(), f"proof-{side}", suffix) for suffix in ("log", "exit"))
        log.write_text(f"{output}\n", encoding="utf-8")
        finished.write_text(f"{code}\n", encoding="utf-8")
        return self.engine.advance(run)

    def both(self, run, first=0, second=0):
        return self.ran(self.ran(run, "hidden-0", first), "hidden-1", second)

    def copy(self, name="test_lock.py"):
        return self.tools.work / "tests" / name

    def file(self, name):
        return (self.kept() / name).read_text(encoding="utf-8")


class Proved(Hidden):
    writes_notes = True

    def test_a_missed_done_line_fails_the_build_that_passes_without_the_step(self):
        run = self.build(self.to_implement([s for s in STEPS if s != "acceptance-tests"]))
        self.assertEqual((run.current["id"], self.tools.commands), ("ai-review", []))
        self.assertIn("VERDICT: PASS", self.file("proof.md"))
        self.setUp()
        run = self.to_proof()
        run = self.ran(run, "hidden-0", 1, f">{CODE}\nE   AssertionError")
        run = self.ran(run, "hidden-1", "timeout")
        self.assertEqual((run.current["id"], run.status), ("implement", "running"))
        self.assertIn("The proof of the change didn't stand", self.tools.prompts[-1][1])
        proof = self.file("proof.md")
        self.assertIn("Done line 1, 'A locked account is refused.': its hidden test fails, with exit code 1.", proof)
        self.assertIn("Done line 2, 'It stays locked.': its hidden test ran past its time limit.", proof)
        self.assertIn("VERDICT: FAILED", proof)
        self.assertNotIn(CODE.strip(), proof)
        self.assertEqual(list(self.kept().glob("proof-*.log")), [])  # where the builder could read them

    def proofs(self):
        return [e["hidden_failed"] for e in self.engine.store.history() if e["type"] == "proof"]

    def test_the_proof_event_counts_the_hidden_tests_that_failed(self):
        self.ran(self.ran(self.to_proof(), "hidden-0", 1), "hidden-1", "timeout")
        self.assertEqual(self.proofs(), [2])

    def test_the_proof_event_counts_none_where_they_pass(self):
        self.both(self.to_proof())
        self.assertEqual(self.proofs(), [0])

    def test_green_hidden_tests_move_on_and_leave_the_worktree_as_it_was(self):
        run = self.to_proof()
        self.assertEqual((run.phase, self.tools.envs[-1]["TEST"]), ("proof-hidden-0", "tests/test_lock.py::test_locks"))
        run = self.ran(run, "hidden-0", 0)
        self.assertEqual(self.tools.envs[-1]["TEST"], "tests/test_stays.py::test_stays")
        run = self.ran(run, "hidden-1", 0)
        self.assertEqual((run.current["id"], len(self.tools.commands)), ("ai-review", 2))
        self.assertEqual(([self.copy().exists(), self.copy("test_stays.py").exists()], run.hidden_laid), ([False, False], []))
        for report in ("proof.md", "evidence.md"):
            self.assertIn("Done line 3, 'The message reads well.': Only a person can judge wording.", self.file(report))

    def test_the_board_shows_a_running_hidden_tests_output(self):
        run = self.to_proof()
        hidden.command_file(self.kept(), "proof-hidden-0", "log").write_text("collected 1 item\n", encoding="utf-8")
        lines = Board.alive(SimpleNamespace(store=self.engine.store), run, 100)
        self.assertIn("collected 1 item", " ".join(line.text for line in lines))

    def test_a_red_proof_takes_its_copies_out_and_the_next_lays_them_again(self):
        run = self.both(self.to_proof(), 1)
        self.assertEqual((self.copy().exists(), run.hidden_laid), (False, []))
        run = self.build(run)
        self.assertEqual(run.phase, "proof-hidden-0")
        self.assertIn(CODE, self.copy().read_text(encoding="utf-8"))

    def test_a_committed_file_that_differs_is_never_written_over_and_proof_parks(self):
        run = self.to_implement()
        fixed = "def test_it():\n    pass  # the agent's fix\n"
        self.copy().parent.mkdir(parents=True)
        self.copy().write_text(fixed, encoding="utf-8")
        self.tools.held = {"tests/test_lock.py": fixed}
        run = self.build(run)
        self.assertEqual((run.status, run.current["id"], self.tools.commands, run.hidden_laid), ("parked", "proof", [], []))
        self.assertIn("committed files differ from them: tests/test_lock.py.", self.file("hidden-tests/stop-reason.md"))
        self.assertNotIn(CODE.strip(), run.reason)
        self.assertEqual(self.copy().read_text(encoding="utf-8"), fixed)
        self.assertFalse(self.copy("test_stays.py").exists())
        self.assertEqual(self.engine.accept(run).current["id"], "ai-review")
        self.assertEqual(self.copy().read_text(encoding="utf-8"), fixed)

    def test_a_copy_the_agent_edited_since_proof_laid_it_is_left_and_proof_parks(self):
        run = self.to_proof()
        edited = "def test_it():\n    pass  # the agent's fix\n"
        self.copy().write_text(edited, encoding="utf-8")
        run.phase = ""
        self.engine.save(run)
        run = self.engine.advance(run)
        self.assertEqual((run.status, run.current["id"], run.hidden_laid), ("parked", "proof", []))
        self.assertIn("edited since proof laid its copies: tests/test_lock.py.", self.file("hidden-tests/stop-reason.md"))
        self.assertNotIn(CODE.strip(), run.reason)
        self.assertEqual(self.copy().read_text(encoding="utf-8"), edited)
        self.assertFalse(self.copy("test_stays.py").exists())

    def test_a_committed_file_that_matches_the_hidden_copy_is_run_and_stays_as_committed(self):
        run = self.to_implement()
        same = f"def test_it():\n{CODE}\n"
        self.copy().parent.mkdir(parents=True)
        self.copy().write_text(same, encoding="utf-8")
        self.tools.held = {"tests/test_lock.py": same}
        run = self.build(run)
        self.assertEqual((run.status, run.phase), ("running", "proof-hidden-0"))
        run = self.both(run)
        self.assertEqual(run.current["id"], "ai-review")
        self.assertEqual(self.copy().read_text(encoding="utf-8"), same)
        self.assertFalse(self.copy("test_stays.py").exists())

    def test_a_proof_that_parks_after_laying_takes_its_copies_out(self):
        run = self.to_proof()
        self.tools.dead.add(run.command_pid)
        run = self.ran(run, "hidden-0", "")
        self.assertEqual(run.status, "parked")
        self.assertEqual((self.copy().exists(), run.hidden_laid), (False, []))

    def test_a_restart_of_the_run_still_knows_its_own_copies(self):
        self.both(self.to_proof(), 1)
        run = self.build(self.to_implement(restart=True))
        self.assertEqual((run.status, run.phase), ("running", "proof-hidden-0"))

    def test_a_file_proof_didnt_put_there_is_never_written_over(self):
        run = self.to_implement()
        self.copy("test_stays.py").parent.mkdir(parents=True)
        self.copy("test_stays.py").write_text("the builder's", encoding="utf-8")
        run = self.build(run)
        self.assertEqual((run.status, run.current["id"], self.tools.commands), ("parked", "proof", []))
        self.assertIn("tests/test_stays.py. Nothing was overwritten.", self.file("hidden-tests/stop-reason.md"))
        self.assertEqual(self.copy("test_stays.py").read_text(encoding="utf-8"), "the builder's")
        self.assertFalse(self.copy().exists())
        self.copy("test_stays.py").unlink()
        self.assertEqual(self.engine.retry(run).phase, "proof-hidden-0")

    def test_a_file_where_a_folder_goes_parks(self):
        run = self.to_implement()
        (self.tools.work / "tests").write_text("a file", encoding="utf-8")
        run = self.build(run)
        self.assertEqual(run.status, "parked")
        self.assertIn("put there: tests.", run.reason)

    def test_the_tests_are_pinned_and_a_reload_carries_on(self):
        run = self.to_proof()
        self.write_tests([ENTRIES[0], ENTRIES[1] | {"test": "swapped"}, ENTRIES[2]])
        run = self.ran(self.engine.store.load("repo", "DE-1"), "hidden-0", 1)
        self.assertEqual(self.tools.envs[-1]["TEST"], "tests/test_stays.py::test_stays")
        self.ran(self.engine.store.load("repo", "DE-1"), "hidden-1", 0)
        self.assertIn("Done line 1", self.file("proof.md"))
        self.assertEqual(len(self.tools.commands), 2)

    def test_a_parked_proof_passed_by_hand_leaves_no_copies(self):
        run = self.both(self.to_proof(), 1)
        for _ in range(2):
            run = self.both(self.build(run), 1)
        self.assertEqual((run.status, run.current["id"]), ("parked", "proof"))
        self.assertEqual(self.engine.accept(run).current["id"], "ai-review")
        self.assertFalse(self.copy().exists())

    def test_a_proof_passed_before_they_ran_says_so(self):
        run = self.to_implement()
        for _ in range(3):
            run = left_as_it_is(self, self.build(run, "Done."))
        self.assertEqual((run.status, run.current["id"]), ("parked", "proof"))
        run = self.engine.accept(run)
        self.finish_agent(run, run.step_agent, "ai-review", REVIEW)
        self.assertIn("didn't run, as the proof stopped before them.", self.file("ai-review.md"))

    def test_a_bug_runs_base_head_then_the_hidden_tests(self):
        run = self.build(self.to_implement(bug="yes"), built(regression=TEST))
        self.assertEqual(run.phase, "proof-base")
        run = self.ran(run, "base", 1)
        run = self.ran(run, "head", 0)
        self.assertEqual((run.phase, run.status), ("proof-hidden-0", "running"))
        run = self.both(run)
        self.assertEqual((run.current["id"], len(self.tools.commands)), ("ai-review", 4))
        self.assertIn("red at the base, green with the change.", self.file("proof.md"))

    def test_a_bugs_report_carries_its_own_result_and_the_hidden_one(self):
        run = self.build(self.to_implement(bug="yes"), built(regression=TEST))
        self.both(self.ran(self.ran(run, "base", 0), "head", 0), 0, 2)
        proof = self.file("proof.md")
        self.assertIn("The test passes at the base", proof)
        self.assertIn("Done line 2, 'It stays locked.': its hidden test fails, with exit code 2.", proof)

    def assert_unverified(self, run, why):
        self.assertEqual((run.current["id"], self.tools.commands), ("ai-review", []))
        run = self.finish_agent(run, run.step_agent, "ai-review", REVIEW)
        self.assertIn(f"- Unverified: the hidden acceptance tests didn't run, as {why}", self.file("ai-review.md"))

    def test_without_a_test_command_they_are_unverified_not_failed(self):
        self.assert_unverified(self.to_proof(commands={}), "the repo has no `test` command.")
        self.assertFalse(self.copy().exists())

    def test_without_a_usable_manifest_they_are_unverified_not_failed(self):
        run = self.to_implement()
        (self.kept() / "hidden-tests" / "manifest.json").unlink()
        self.assert_unverified(self.build(run), "their manifest is missing or unusable.")


class PassedByHand(Hidden):
    writes_notes = True

    def stopped_red(self, bug="no", note="The test is stale."):
        """Stopped at proof's cap with line 1's test red, then passed."""
        run = self.round(self.to_implement(bug=bug))
        for _ in range(2):
            run = self.round(run)
        self.assertEqual((run.status, run.current["id"]), ("parked", "proof"))
        return self.engine.accept(run, note)

    def round(self, run, first=1, second=0):
        run = self.build(run, built(regression=TEST) if run.bug else None)
        if run.bug:
            run = self.ran(self.ran(run, "base", 1), "head", 0)
        return self.both(run, first, second)

    def again(self, run):
        run.status, run.reason = "parked", "The review stopped."
        self.engine.save(run)
        return self.engine.retry(run, to="implement")

    def last_proof(self):
        return [e for e in self.engine.store.history() if e["type"] == "proof"][-1]

    def test_a_passed_line_that_fails_again_goes_on_and_is_recorded(self):
        for bug in ("no", "yes"):
            with self.subTest(bug=bug):
                self.setUp()
                run = self.round(self.again(self.stopped_red(bug)))
                self.assertEqual(run.current["id"], "ai-review")
                proof = self.file("proof.md")
                self.assertIn("## Failed on lines you passed by hand", proof)
                self.assertIn("Done line 1, 'A locked account is refused.': its hidden test fails, with exit code 1.", proof)
                self.assertIn("VERDICT: PASS", proof)
                self.assertNotIn(CODE.strip(), proof)
                self.assertEqual((self.last_proof()["hidden_failed"], self.last_proof()["passed_failed"]), (0, 1))
                self.finish_agent(run, run.step_agent, "ai-review", REVIEW)
                self.assertIn("You passed that line by hand", self.file("ai-review.md"))

    def test_a_line_not_passed_still_sends_the_run_back(self):
        run = self.round(self.again(self.stopped_red()), second=1)
        self.assertEqual(run.current["id"], "implement")
        self.assertEqual((self.last_proof()["hidden_failed"], self.last_proof()["passed_failed"]), (1, 1))

    def test_a_new_done_line_that_fails_sends_the_run_back(self):
        run = self.stopped_red()
        (self.kept() / "tasks.md").write_text(TASKS.replace("- It stays", "- A new rule.\n- It stays"), encoding="utf-8")
        self.write_tests([ENTRIES[0], {**ENTRIES[1], "line": 2}, {"line": 3, "reason": "No test."}, {"line": 4, "reason": "No test."}])
        run = self.round(self.again(run), second=1)
        self.assertEqual(run.current["id"], "implement")
        self.assertIn("Done line 2, 'A new rule.': its hidden test fails", self.file("proof.md"))

    def test_sending_the_tests_back_keeps_passed_lines_and_a_restart_drops_them(self):
        run = self.stopped_red()
        before = run.passed_lines
        run.status, run.reason = "parked", "The review stopped."
        self.engine.save(run)
        run = self.engine.retry(run, to="acceptance-tests")
        self.assertEqual(run.passed_lines, before)
        run = self.engine.start("repo", "DE-1", self.root, "main", run.pipeline, self.source, commands=run.commands, restart=True)
        self.assertEqual(run.passed_lines, [])

    def test_a_rewritten_test_file_or_command_or_line_sends_the_run_back(self):
        tree = lambda: self.kept() / "hidden-tests" / "tree" / "tests" / "test_lock.py"
        rewrites = {
            "file": lambda: tree().write_text("def test_it():\n    assert False\n", encoding="utf-8"),
            "command": lambda: self.write_tests([{**ENTRIES[0], "test": "tests/test_lock.py"}, *ENTRIES[1:]]),
            "line": lambda: (self.kept() / "tasks.md").write_text(TASKS.replace("is refused", "is turned away"), encoding="utf-8"),
        }
        for what, rewrite in rewrites.items():
            with self.subTest(what):
                self.setUp()
                run = self.stopped_red()
                rewrite()
                self.assertEqual(self.round(self.again(run)).current["id"], "implement")

    def test_a_renumbered_line_stays_passed(self):
        run = self.stopped_red()
        (self.kept() / "tasks.md").write_text(TASKS.replace("- A locked", "- New first.\n- A locked"), encoding="utf-8")
        self.write_tests([{**ENTRIES[0], "line": 2}, {**ENTRIES[1], "line": 3}, {"line": 1, "reason": "No test."}])
        self.assertEqual(self.round(self.again(run)).current["id"], "ai-review")

    def test_a_proof_that_stopped_partway_passes_what_had_failed(self):
        run = self.ran(self.to_proof(), "hidden-0", 1)
        self.tools.work.joinpath("made-by-the-test").write_text("x", encoding="utf-8")
        self.tools.proof_trees = ["changed"]
        run = self.ran(run, "hidden-1", 1)
        self.assertEqual(run.status, "parked")
        self.assertIn("changed files, which would land in the PR", run.reason)
        self.assertIn("Done line 1, 'A locked account is refused.'", run.reason)
        self.assertNotIn("It stays locked.", run.reason)
        self.assertNotIn(ENTRIES[0]["test"], run.reason)
        self.assertEqual([line["line"] for line in self.engine.accept(run).passed_lines], ["A locked account is refused."])

    def test_a_stop_names_the_failed_lines_where_the_clean_up_fails_too(self):
        run = self.ran(self.to_proof(), "hidden-0", 1)
        self.tools.proof_trees = ["changed"]
        with patch.object(self.tools, "unlay", side_effect=ToolError("no room")):
            run = self.ran(run, "hidden-1", 1)
        self.assertIn("putting them back failed: no room", run.reason)
        self.assertIn("Done line 1, 'A locked account is refused.'", run.reason)

    def test_a_stop_on_a_tool_error_names_the_failed_lines(self):
        run = self.ran(self.to_proof(), "hidden-0", 1)
        with patch.object(self.tools, "proof_snapshot", side_effect=ToolError("git write-tree failed")):
            run = self.ran(run, "hidden-1", 0)
        self.assertEqual(run.status, "parked")
        self.assertTrue(run.reason.startswith("proof failed: git write-tree failed"), run.reason)
        self.assertIn("Done line 1, 'A locked account is refused.'", run.reason)

    def test_a_stop_with_no_failed_line_to_waive_names_none(self):
        self.tools.proof_trees = ["head-tree", "changed"]
        run = self.ran(self.to_proof(), "hidden-0", 1)
        self.assertEqual(run.status, "parked")
        self.assertNotIn("Done line", run.reason)

    def test_a_stop_leaves_out_a_line_passed_before(self):
        run = self.ran(self.build(self.again(self.stopped_red())), "hidden-0", 1)
        self.tools.proof_trees = ["changed"]
        run = self.ran(run, "hidden-1", 1)
        self.assertEqual(run.status, "parked")
        self.assertNotIn("Done line", run.reason)

    def test_a_second_pass_on_a_line_replaces_the_first(self):
        run = self.stopped_red(note="The old note.")
        (self.kept() / "hidden-tests" / "tree" / "tests" / "test_lock.py").write_text("def test_it():\n    assert False\n", encoding="utf-8")
        run = self.again(run)
        for _ in range(3):
            run = self.round(run)
        run = self.engine.accept(run, "The new note.")
        self.assertEqual(self.engine.facts(run)["passed_lines"], [{"line": "A locked account is refused.", "note": "The new note."}])
        self.assertEqual(self.round(self.again(run)).current["id"], "ai-review")

    def test_two_lines_with_the_same_text_passed_at_once_both_stay_passed(self):
        run = self.to_implement()
        (self.kept() / "tasks.md").write_text(TASKS.replace("It stays locked.", "A locked account is refused."), encoding="utf-8")
        for _ in range(3):
            run = self.round(run, second=1)
        run = self.engine.accept(run)
        self.assertEqual(len(run.passed_lines), 2)
        self.assertEqual(self.round(self.again(run), second=1).current["id"], "ai-review")

    def test_a_pass_ignores_an_earlier_rounds_failures(self):
        run = self.round(self.to_implement())
        self.copy().parent.mkdir(exist_ok=True)
        self.copy().write_text("someone else's\n", encoding="utf-8")
        run = self.build(run)
        self.assertEqual((run.status, run.current["id"]), ("parked", "proof"))
        self.assertEqual(self.engine.accept(run).passed_lines, [])

    def test_a_pass_at_another_step_passes_no_line(self):
        run = self.round(self.to_implement())
        run.status, run.reason = "parked", "The build stopped."
        self.assertEqual(self.engine.accept(run).passed_lines, [])

    def test_explain_lists_the_passed_lines_with_the_note(self):
        for note, said in (("The test is stale.", "The test is stale."), ("", "none")):
            with self.subTest(note):
                self.setUp()
                run = self.stopped_red(note=note)
                self.assertEqual(self.engine.facts(run)["passed_lines"], [{"line": "A locked account is refused.", "note": note}])
                self.assertIn(f"Passed by hand: A locked account is refused. Note: {said}", self.engine.explain(run))

    def test_explain_shows_a_note_of_several_lines_on_one(self):
        run = self.stopped_red(note="The test is stale.\n\nSee the thread.\r\nBye.")
        self.assertIn("Passed by hand: A locked account is refused. Note: The test is stale. See the thread. Bye.", self.engine.explain(run).splitlines())
        self.assertEqual(run.passed_lines[0]["note"], "The test is stale.\n\nSee the thread.\r\nBye.")

    def test_a_run_saved_before_passed_lines_loads_with_none(self):
        run = self.to_proof()
        path = self.engine.store.path(run.repo, run.key)
        saved = json.loads(path.read_text(encoding="utf-8"))
        del saved["passed_lines"], saved["hidden_red"]
        path.write_text(json.dumps(saved), encoding="utf-8")
        self.assertEqual(self.engine.store.load(run.repo, run.key).passed_lines, [])


class RetriedBack(Hidden):
    def stopped(self):
        run = self.to_proof()
        run.status, run.reason = "parked", "The proof stopped."
        self.engine.save(run)
        return run

    def test_a_proof_stop_sent_back_writes_the_hidden_tests_again_from_the_ticket_as_it_is(self):
        run = self.stopped()
        self.assertTrue(self.copy().exists())
        (self.kept() / "proof.md").write_text("old proof\n", encoding="utf-8")
        self.source.get = lambda key: Ticket(key, "Title", "A rule settled later")
        run = self.engine.retry(run, "The rule changed", to="acceptance-tests")
        self.assertEqual((run.current["id"], run.status), ("acceptance-tests", "running"))
        self.assertIn("A rule settled later", self.file("brief.md"))
        self.assertIn("The rule changed", self.file("feedback.md"))
        self.assertFalse((self.kept() / "hidden-tests" / "tree").exists())
        self.assertFalse((self.kept() / "proof.md").exists())
        self.assertEqual(self.file("stale-1.proof.md"), "old proof\n")
        self.assertEqual(run.hidden_laid, [])
        self.assertEqual([(e["step"], e["sender"]) for e in self.engine.store.history() if e["type"] == "sent_to"], [("acceptance-tests", "proof")])

    NEW = [{"line": 1, "files": ["tests/test_new.py"], "test": "tests/test_new.py::test_new"}, {"line": 2, "reason": "No way to test it."}, ENTRIES[2]]

    def rewrite(self, run, entries=NEW):
        """The writer, sent back to, leaves these entries and finishes."""
        run = self.engine.retry(run, "The design changed.", to="acceptance-tests")
        self.write_tests(entries)
        self.set("tree", "tests", "test_new.py").write_text(f"def test_new():\n{CODE}  # new\n", encoding="utf-8")
        return self.finish_agent(run, run.step_agent, "acceptance-tests", "VERDICT: READY\n")

    def stop(self, run):
        run.status, run.reason = "parked", "Stopped."
        self.engine.save(run)
        return run

    def set(self, *parts):
        return self.kept().joinpath("hidden-tests", *parts)

    def manifest(self, *parts):
        return json.loads(self.set(*parts, "manifest.json").read_text(encoding="utf-8"))["lines"]

    def test_a_fresh_writer_gets_the_plan_and_the_note_and_proof_runs_its_tests(self):
        run = self.engine.retry(self.stopped(), "The design changed.", to="acceptance-tests")
        self.assertTrue(run.step_agent.endswith("-acceptance-tests-2"), run.step_agent)
        prompt = self.tools.prompts[-1][1]
        for said in ("tasks.md", "feedback.md", str(self.set("earlier", "1"))):
            self.assertIn(said, prompt)
        self.write_tests(self.NEW)
        self.set("tree", "tests", "test_new.py").write_text("def test_new():\n    pass\n", encoding="utf-8")
        run = self.build(self.finish_agent(run, run.step_agent, "acceptance-tests", "VERDICT: READY\n"))
        self.assertEqual((run.phase, self.tools.envs[-1]["TEST"]), ("proof-hidden-0", "tests/test_new.py::test_new"))
        self.assertEqual([e["test"] for e in run.hidden_entries if "test" in e], ["tests/test_new.py::test_new"])

    def test_the_first_writing_gets_no_word_of_a_build_or_of_older_tests(self):
        self.to_implement()
        [prompt] = [text for _, text in self.tools.prompts if "hidden-tests/manifest.json" in text]
        for said in ("before-build", "earlier", "The last tests are in"):
            self.assertNotIn(said, prompt)

    def test_a_writer_after_a_build_is_pointed_at_the_code_from_before_it(self):
        run = self.stopped()
        self.tools.built = True
        run = self.engine.retry(run, to="acceptance-tests")
        before = self.set("before-build")
        self.assertIn(f"only in `{before}`", self.tools.prompts[-1][1])
        self.assertIn("Never read the worktree", self.tools.prompts[-1][1])
        self.write_tests(ENTRIES)
        self.finish_agent(run, run.step_agent, "acceptance-tests", "VERDICT: READY\n")
        self.assertFalse(before.exists())

    def test_two_rewrites_keep_both_earlier_sets(self):
        run = self.rewrite(self.stopped())
        self.rewrite(self.stop(run), ENTRIES)
        self.assertEqual([self.manifest("earlier", "1"), self.manifest("earlier", "2"), self.manifest()], [ENTRIES, self.NEW, ENTRIES])
        self.assertTrue(self.set("earlier", "1", "tree", "tests", "test_lock.py").exists())

    def test_a_rewrite_stopped_or_retried_halfway_keeps_the_last_finished_set(self):
        run = self.engine.retry(self.stopped(), to="acceptance-tests")
        self.write_tests(self.NEW[1:])  # half a set, then the run stops
        self.engine.retry(self.stop(run))
        self.assertEqual((self.manifest("earlier", "1"), self.set("manifest.json").exists()), (ENTRIES, False))
        self.assertEqual([path.name for path in self.set("earlier").iterdir()], ["1"])

    def test_every_kept_set_is_refused_to_all_but_the_writer_after_a_restart_too(self):
        run = self.rewrite(self.stopped())
        self.tools.statuses[run.step_agent] = "idle"
        again = self.engine.start("repo", "DE-1", self.root, "main", run.pipeline, self.source, commands=run.commands, restart=True)
        self.assertEqual([self.manifest("earlier", "1"), self.manifest("earlier", "2")], [ENTRIES, self.NEW])
        self.assertEqual(list(self.kept().glob("hidden-tests-*")), [])
        denied = self.tools.launches[again.step_agent or again.agent].settings["permissions"]["deny"]
        folder = self.kept() / "hidden-tests"
        for rule in (f"Read(/{folder}/**)", f"Read(/{folder}-*/**)", "Bash(*hidden-tests*)"):
            self.assertIn(rule, denied)
            self.assertTrue(hidden.is_rule(rule), rule)

    def test_the_writers_report_may_not_quote_a_kept_test(self):
        run = self.engine.retry(self.stopped(), to="acceptance-tests")
        self.write_tests(self.NEW[1:])
        self.finish_agent(run, run.step_agent, "acceptance-tests", f"{CODE}\nVERDICT: READY\n")
        self.assertIn("take all test code out", self.tools.prompts[-1][1])

    def test_self_review_says_what_the_rewrite_did_to_each_done_lines_test(self):
        run = self.to_proof()
        self.assertNotIn("Hidden test ", self.engine.handover(run))
        run = self.rewrite(self.stop(run), [ENTRIES[0], {"line": 2, "reason": "No way."}, {"line": 3, "files": ["tests/test_new.py"], "test": "tests/test_new.py::test_new"}])
        said = self.engine.handover(run)
        for line in ("kept: A locked account is refused.", "removed: It stays locked.", "added: The message reads well."):
            self.assertIn(f"- Hidden test {line}", said)
        for secret in ("test_new", "test_lock", CODE.strip()):
            self.assertNotIn(secret, said)
        run = self.rewrite(self.stop(run), [{**ENTRIES[0], "test": "tests/test_lock.py"}, *ENTRIES[1:]])
        self.assertIn("- Hidden test changed: A locked account is refused.", self.engine.handover(run))

    def test_a_copy_the_new_tests_drop_is_gone_before_the_next_proof(self):
        run = self.stopped()
        run = self.engine.retry(run, to="acceptance-tests")
        run = self.finish_agent(run, run.step_agent, "acceptance-tests", "VERDICT: READY\n")
        self.assertFalse(self.copy("test_stays.py").exists())
        self.assertFalse(self.copy().exists())

    def test_a_bad_target_leaves_a_stopped_run_as_it_was(self):
        run = self.stopped()
        before, seen = (self.engine.store.load(run.repo, run.key), len(self.engine.store.history()))
        for to in ("nope", "proof", "ai-review"):
            with self.subTest(to), self.assertRaisesRegex(KeyError, "Choose from: tasks, acceptance-tests, implement"):
                self.engine.retry(run, to=to)
        self.assertEqual((self.engine.store.load(run.repo, run.key), len(self.engine.store.history())), (before, seen))
        self.assertTrue(self.copy().exists())

    def test_a_running_run_takes_no_send_back(self):
        run = self.to_proof()
        with self.assertRaisesRegex(KeyError, "isn't stopped"):
            self.engine.retry(run, to="acceptance-tests")


if __name__ == "__main__":
    unittest.main()
