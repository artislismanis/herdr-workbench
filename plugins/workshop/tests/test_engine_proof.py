import isolation  # noqa: F401
import shutil
import unittest

from fakes import Case, Ticket, to_draft

from workshop.pipeline import load
from workshop.tools import script

PASSING = "| Keeps the lines | pass | `test_keeps` |\n| Says so | unverified | — |"
FAILING = "| Keeps the lines | fail | `test_keeps` |"
TEST = "\n\n## Regression test\n\nTest: tests/test_a.py::test_keeps\nFiles: tests/test_a.py"
REVIEW = "## Findings\n\nVERDICT: PASS\n"


def built(rows=PASSING, regression=TEST):
    return f"## Acceptance criteria\n\n| Criterion | Status | Evidence |\n|---|---|---|\n{rows}{regression}\n\n## How to revert\n\nrevert the squash commit\n"


class Proving(Case):
    def setUp(self):
        super().setUp()
        self.marked = False  # the tracker calls it a bug
        self.source.get = lambda key: Ticket(key, "Title", "Body", bug=self.marked)
        self.commands = {"test": 'pytest "$TEST"'}

    def to_proof(self, report=None, bug="no"):
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft("proof"), self.source, commands=self.commands)
        run = self.finish_agent(run, "ws-de-1", "tasks", f"Bug: {bug}\nVERDICT: READY\n")
        return self.finish_agent(run, run.step_agent, "implement", built() if report is None else report)

    def ran(self, run, side, code, output="ran"):
        """The test command ends, and the next look takes it in."""
        (self.kept() / f"proof-{side}.log").write_text(f"{output}\n", encoding="utf-8")
        (self.kept() / f"proof-{side}.exit").write_text(f"{code}\n", encoding="utf-8")
        return self.engine.advance(run)

    def proved(self, base, head, **kwargs):
        run = self.to_proof(bug="yes", **kwargs)
        return self.ran(self.ran(run, "base", base), "head", head)

    def events(self, run, kind):
        return [e for e in self.engine.store.events(run) if e["type"] == kind]

    def file(self, name):
        return (self.kept() / name).read_text(encoding="utf-8")

    def sent_back(self, run):
        """The step that has the run now, having been sent back by the proof."""
        self.assertEqual((run.current["id"], run.status), ("implement", "running"))
        self.assertIn("The proof of the change didn't stand", self.tools.prompts[-1][1])
        return self.file("proof.md") if (self.kept() / "proof.md").exists() else self.file("proof-1.md")


class Table(Proving):
    def test_a_fail_row_blocks_and_parks_after_two_rounds(self):
        run = self.to_proof(built(FAILING, ""))
        self.assertIn("Keeps the lines: the row says fail.", self.sent_back(run))
        run = self.finish_agent(run, run.step_agent, "implement", built(FAILING, ""))
        run = self.finish_agent(run, run.step_agent, "implement", built(FAILING, ""))
        self.assertEqual((run.status, run.current["id"]), ("parked", "proof"))
        self.assertIn("after 2 rounds", run.reason)

    def test_a_report_without_the_table_blocks(self):
        self.assertIn("has no table", self.sent_back(self.to_proof("Done.")))

    def test_work_that_isnt_a_bug_needs_only_the_table(self):
        run = self.to_proof(built(regression=""))
        self.assertEqual(run.current["id"], "ai-review")
        self.assertEqual(self.tools.commands, [])
        self.assertEqual(self.events(run, "proof")[0]["unverified"], 1)


class Bugs(Proving):
    def test_a_bug_without_a_regression_test_blocks_whoever_says_its_a_bug(self):
        for marked, said in ((True, "no"), (False, "yes")):
            with self.subTest(marked=marked, said=said):
                self.setUp()
                self.marked = marked
                run = self.to_proof(built(regression=""), bug=said)
                self.assertIn("no `## Regression test`", self.sent_back(run))
                self.assertIn(("The tracker marks this ticket a bug." in self.file("brief.md")), (marked,))

    def test_the_task_list_rewritten_after_the_tasks_step_still_needs_the_proof(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft("proof"), self.source, commands=self.commands)
        run = self.finish_agent(run, "ws-de-1", "tasks", "Bug: yes\nVERDICT: READY\n")
        (self.kept() / "tasks.md").write_text("Bug: no\nVERDICT: READY\n", encoding="utf-8")
        run = self.finish_agent(run, run.step_agent, "implement", built(regression=""))
        self.assertIn("no `## Regression test`", self.sent_back(run))

    def test_a_tasks_step_passed_by_hand_still_says_its_a_bug(self):
        run = self.start()
        (self.kept() / "tasks.md").write_text("Bug: yes\n", encoding="utf-8")
        self.tools.statuses["ws-de-1"] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(run.status, "parked")
        self.assertTrue(self.engine.accept(run).bug)

    def test_a_listed_file_that_isnt_there_blocks(self):
        self.tools.missing = ["tests/test_a.py"]
        self.assertIn("lists tests/test_a.py", self.sent_back(self.to_proof(bug="yes")))
        self.assertEqual(self.tools.laid, [])

    def test_a_file_of_yours_where_the_base_has_one_stops_the_run_before_anything_is_laid(self):
        self.tools.blocked = ["config.json"]
        run = self.to_proof(bug="yes")
        self.assertEqual((run.status, run.proof_laid, self.tools.laid, self.tools.commands), ("parked", False, [], []))
        self.assertIn("config.json", run.reason)
        self.tools.blocked = []
        self.assertEqual(self.engine.retry(run).phase, "proof-base")

    def test_red_at_the_base_and_green_with_the_change_passes(self):
        run = self.to_proof(bug="yes")
        self.assertEqual((run.phase, self.tools.laid, self.tools.commands), ("proof-base", ["base-tree"], ['pytest "$TEST"']))
        self.assertEqual(self.tools.envs[-1]["TEST"], "tests/test_a.py::test_keeps")
        run = self.ran(run, "base", 1, "AssertionError: lost a line")
        self.assertEqual((run.phase, self.tools.laid, run.proof_laid), ("proof-head", ["base-tree", "head-tree"], False))
        run = self.ran(run, "head", 0)
        self.assertEqual(run.current["id"], "ai-review")
        proof = self.file("proof.md")
        for words in ("Result: red at the base, green with the change.", "AssertionError: lost a line", "exit code 1", "exit code 0", "VERDICT: PASS"):
            self.assertIn(words, proof)
        evidence = self.file("evidence.md")
        self.assertIn("| Keeps the lines | `test_keeps` |", evidence)
        self.assertIn("AssertionError: lost a line", evidence)
        self.assertNotRegex(evidence, r"\|\s*(pass|fail|unverified)\s*\|")
        self.assertNotIn("Status", evidence)
        logged = self.events(run, "proof")[0]
        self.assertEqual((logged["bug"], logged["base"], logged["head"], logged["skipped"]), (True, "1", "0", False))
        self.assertIn("evidence.md", self.tools.prompts[-1][1])

    def test_green_at_the_base_blocks(self):
        self.assertIn("proves nothing", self.sent_back(self.proved(0, 0)))

    def test_red_with_the_change_blocks(self):
        self.assertIn("fails, with exit code 2", self.sent_back(self.proved(1, 2)))

    def test_a_base_run_past_its_limit_is_red_and_marked_so(self):
        run = self.to_proof(bug="yes")
        self.now += 45 * 60 + 1
        run = self.engine.advance(run)
        self.assertEqual((run.phase, self.tools.stopped), ("proof-head", [4242]))
        run = self.ran(run, "head", 0)
        self.assertIn("ran past its time limit at the base", self.file("proof.md"))
        self.assertEqual(self.events(run, "proof")[0]["base"], "timeout")

    def test_a_base_run_that_was_killed_isnt_counted_red(self):
        run = self.to_proof(bug="yes")
        self.tools.dead = {4242}
        self.now += 45 * 60 + 1
        run = self.engine.advance(run)
        self.assertEqual((run.status, run.proof_laid, self.tools.laid[-1], self.tools.stopped), ("parked", False, "head-tree", []))
        self.assertIn("ended without an exit code", run.reason)
        self.tools.dead = set()
        self.assertEqual(self.engine.retry(run).phase, "proof-base")

    def test_a_redo_from_after_the_tasks_still_needs_the_proof(self):
        run = self.to_proof(bug="yes")
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft("proof"), self.source, restart=True, commands=self.commands, at=1)
        self.assertEqual((run.bug, run.current["id"]), (True, "implement"))
        run = self.finish_agent(run, run.step_agent or run.agent, "implement", built(regression=""))
        self.assertIn("no `## Regression test`", self.sent_back(run))

    def test_the_repos_qa_minutes_limit_each_run(self):
        self.engine.qa_minutes_for = lambda run: 90
        self.to_proof(bug="yes")
        self.assertEqual(self.tools.limits[-1][0], 90 * 60)

    def test_without_a_test_command_the_proof_is_unverified_and_the_run_goes_on(self):
        self.commands = {}
        run = self.to_proof(bug="yes")
        self.assertEqual(run.current["id"], "ai-review")
        self.assertEqual((self.tools.commands, self.tools.laid), ([], []))
        self.assertIn("Result: unverified", self.file("proof.md"))
        self.assertTrue(self.events(run, "proof")[0]["skipped"])
        self.assertIn("UNVERIFIED", [e.get("verdict") for e in self.events(run, "step")])
        run = self.finish_agent(run, run.step_agent, "ai-review", REVIEW)
        review = self.file("ai-review.md")
        self.assertIn("## Needs you", review)
        self.assertIn("- Unverified: Says so", review)
        self.assertIn("proof didn't run", review)
        handover = self.engine.handover(run)
        self.assertIn("- Unverified: Says so", handover)
        self.assertIn("- Unverified: the bug's red-to-green proof didn't run", handover)
        self.assertTrue(review.rstrip().endswith("VERDICT: PASS"))
        self.engine._say_unverified(run, next(s for s in run.pipeline["steps"] if s["id"] == "ai-review"))
        self.assertEqual(self.file("ai-review.md"), review)

    def test_the_test_command_is_one_string(self):
        self.assertEqual(script('pytest "$TEST"'), 'pytest "$TEST"')
        self.assertEqual(next(s for s in load("ticket")["steps"] if s["id"] == "proof")["then"]["FAILED"]["goto"], "implement")


class Interrupted(Proving):
    """The base's files never outlive the base run, whatever stops it."""

    def test_a_look_while_the_base_run_goes_on_leaves_it_be(self):
        run = self.to_proof(bug="yes")
        run = self.fresh_engine().advance(run)
        self.assertEqual((run.phase, run.proof_laid, self.tools.laid), ("proof-base", True, ["base-tree"]))

    def test_a_tick_that_died_before_the_test_began_puts_the_files_back_first(self):
        run = self.to_proof(bug="yes")
        run.phase, run.command_pid = "", 0
        run = self.fresh_engine().advance(run)
        self.assertEqual(self.tools.laid, ["base-tree", "head-tree", "base-tree"])
        self.assertEqual(run.phase, "proof-base")

    def test_a_run_that_changes_files_parks_with_both_trees(self):
        run = self.to_proof(bug="yes")
        self.tools.proof_trees, self.tools.touched_files = ["other-tree"], ["coverage.xml"]
        run = self.ran(run, "base", 1)
        self.assertEqual((run.status, run.proof_laid), ("parked", False))
        for words in ("coverage.xml", "head-tree", "other-tree", "git show head-tree:<path>", "would land in the PR"):
            self.assertIn(words, run.reason)

    def test_a_stop_during_the_base_run_puts_the_files_back_and_a_pass_moves_on_with_them(self):
        def fails(pid):
            raise OSError("not allowed")

        run = self.to_proof(bug="yes")
        self.tools.stop_command = fails  # past its limit, and it can't be stopped
        self.now += 45 * 60 + 1
        run = self.engine.advance(run)
        self.assertEqual((run.status, run.proof_laid, self.tools.laid[-1]), ("parked", True, "base-tree"))
        del self.tools.stop_command
        run = self.engine.accept(run)
        self.assertEqual((run.current["id"], run.proof_laid, self.tools.laid[-1]), ("ai-review", False, "head-tree"))

    def test_an_error_mid_proof_puts_the_files_back_before_parking(self):
        def fails(*args, **kwargs):
            raise OSError("no sh")

        self.tools.start_command = fails
        run = self.to_proof(bug="yes")
        self.assertEqual((run.status, run.proof_laid, self.tools.laid), ("parked", False, ["base-tree", "head-tree"]))

    def test_files_that_cant_be_put_back_are_never_read_or_committed(self):
        run = self.to_proof(bug="yes")
        self.tools.lay_fails = True
        run = self.ran(run, "base", 1)
        self.assertEqual((run.status, run.proof_laid), ("parked", True))
        run = self.engine.accept(run)
        self.assertEqual((run.status, self.tools.commits), ("parked", []))
        self.assertIn("Putting the change's files back", run.reason)
        self.tools.lay_fails = False
        run = self.engine.retry(run)
        self.assertEqual((run.status, run.proof_laid, self.tools.laid[-1]), ("running", False, "head-tree"))

    def test_a_checkout_that_went_and_couldnt_be_made_again_is_never_restored_into(self):
        def fails(*args, **kwargs):
            raise OSError("disk full")

        run = self.to_proof(bug="yes")
        shutil.rmtree(run.worktree)
        self.tools.worktree = fails
        run = self.engine.advance(run)
        self.assertEqual((run.status, run.worktree, run.proof_laid), ("parked", "", False))
        self.engine.drop(run)
        self.assertEqual(self.tools.laid, ["base-tree"])

    def test_an_empty_worktree_is_never_restored_into(self):
        for stop in ("drop", "restart"):
            with self.subTest(stop=stop):
                self.setUp()
                run = self.to_proof(bug="yes")
                self.tools.lay_fails = True
                run = self.ran(run, "base", 1)
                self.tools.lay_fails = False
                run.worktree = ""
                self.engine.save(run)
                if stop == "drop":
                    self.engine.drop(run)
                else:
                    self.engine.start("repo", "DE-1", self.root, "main", to_draft("proof"), self.source, restart=True, commands=self.commands)
                self.assertEqual(self.tools.laid, ["base-tree"])

    def test_dropping_a_run_puts_the_files_back(self):
        run = self.to_proof(bug="yes")
        self.tools.lay_fails = True
        run = self.ran(run, "base", 1)
        self.tools.lay_fails = False
        self.engine.drop(run)
        self.assertEqual(self.tools.laid[-1], "head-tree")


if __name__ == "__main__":
    unittest.main()
