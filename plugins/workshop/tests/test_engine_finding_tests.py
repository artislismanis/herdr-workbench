import isolation  # noqa: F401
import json
import unittest

from fakes import Case, to_draft
from workshop.board import Board

PROSE = "## Findings\n\n### F1 blocking: Lines are lost\n\nIn a.py:3.\n\nVERDICT: CHANGES_NEEDED\n"
TESTED = PROSE.replace("In a.py:3.\n", "In a.py:3.\n\nTest: tests/test_f1.py::test_lines\nFiles: tests/test_f1.py\n")
COPY = "def test_lines(): assert kept()\n"
PATH = "tests/test_f1.py"


class FindingTests(Case):
    writes_notes = True

    def setUp(self):
        super().setUp()
        self.tools.read_file = lambda path: path.read_text() if path.is_file() else None  # the copies and the checkout are real files here

    def review(self, report=TESTED, commands=None, copy=COPY, also=()):
        """To the send-back of a first review, with no `qa` command."""
        commands = {"test": "pytest"} if commands is None else commands
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, commands=commands)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "implement")
        self.copy = self.kept() / "finding-tests" / "F1" / PATH
        if copy is not None:
            self.copy.parent.mkdir(parents=True)
            self.copy.write_text(copy)
        for fid in also:  # written by the review, so after the claim
            report = report.replace("VERDICT", self.another(fid) + "VERDICT")
        return self.finish_agent(run, run.step_agent, "ai-review", report)

    def land(self, text=COPY):
        (self.tools.work / "tests").mkdir(parents=True, exist_ok=True)
        (self.tools.work / PATH).write_text(text)

    def rework(self, run, report="done"):
        return self.finish_agent(run, run.step_agent, "implement", report)

    def ran(self, run, code):
        """The test now running ends with this exit code."""
        (self.kept() / f"{run.phase}.log").write_text(f"output of {run.phase}\n")
        (self.kept() / f"{run.phase}.exit").write_text(f"{code}\n")
        return self.engine.advance(run)

    def report(self):
        return (self.kept() / "finding-tests.md").read_text()

    def test_both_review_prompts_ask_only_with_a_test_command(self):
        self.review(commands={})
        self.assertNotIn("finding-tests/<id>/<path>", self.tools.prompts[-2][1])
        self.assertFalse((self.kept() / "finding-tests.json").exists())

    def test_both_review_prompts_ask_with_one(self):
        run = self.review()
        first = next(text for _, text in self.tools.prompts if "independent reviewer" in text)
        self.assertIn(f"{self.kept()}/finding-tests/<id>/<path>", first)
        self.assertIn("`test` command is `pytest`", first)
        run = self.ran(self.ran(self.rework_and_land(run), 1), 0)
        self.assertEqual(run.current["id"], "ai-review")
        again = self.tools.prompts[-1][1]
        self.assertIn("Another reviewer sent it back", again)
        self.assertIn("finding-tests/<id>/<path>", again)

    def test_both_review_prompts_say_to_follow_the_repos_test_rules(self):
        run = self.ran(self.ran(self.rework_and_land(self.review()), 1), 0)
        first = next(text for _, text in self.tools.prompts if "independent reviewer" in text)
        for sent in (first, self.tools.prompts[-1][1]):
            self.assertIn("Follow them all, any on the first import included", sent)
            self.assertIn("read the rules this repo has for tests", sent)
        self.assertEqual(run.current["id"], "ai-review")

    def rework_and_land(self, run):
        self.land()
        return self.rework(run)

    def test_the_rework_is_told_to_land_it(self):
        self.review()
        sent = self.tools.prompts[-1][1]
        self.assertIn(f"- F1: put `{self.copy}` at `{PATH}`, and make `TEST=tests/test_f1.py::test_lines` pass.", sent)
        self.assertIn("## Disputed", sent)
        self.assertIn("Run each one before you end your turn", sent)
        self.assertIn("Use the `test` command, `pytest`.", sent)

    def test_red_at_the_reviewed_code_then_green_passes_with_no_qa_command(self):
        run = self.rework_and_land(self.review())
        self.assertEqual((run.current["id"], run.phase), ("qa", "proof-red-F1"))
        self.assertEqual(self.tools.envs[-1]["TEST"], "tests/test_f1.py::test_lines")
        run = self.ran(run, 1)
        self.assertEqual(run.phase, "proof-green-F1")
        self.assertTrue(run.proof_laid)
        self.assertEqual(self.engine.advance(run).phase, "proof-green-F1")  # a tick leaves the laid files alone
        run = self.ran(run, 0)
        self.assertEqual((run.current["id"], run.proof_laid), ("ai-review", False))
        self.assertIn("output of proof-red-F1", self.report())
        self.assertIn("output of proof-green-F1", self.report())
        self.assertIn("VERDICT: PASS", self.report())

    def test_a_test_that_passes_at_the_reviewed_code_holds_nothing(self):
        run = self.ran(self.rework(self.review()), 0)  # not landed, and no green run
        self.assertEqual(run.current["id"], "ai-review")
        self.assertIn("didn't fail at the code the review read", self.report())
        self.assertEqual(len(self.tools.commands), 1)

    def test_red_with_the_change_goes_back_then_parks_at_the_cap(self):
        run = self.review()
        (self.kept() / "premise.md").write_text("PREMISE: the first cause\n")
        run = self.rework_and_land(run)
        run = self.ran(self.ran(run, 1), "timeout")
        self.assertEqual((run.current["id"], run.status), ("implement", "running"))
        self.assertIn("F1: with the change the test ran past its time limit.", self.report())
        self.assertIn("finding-tests.md", self.tools.prompts[-1][1])
        self.tools.replies = ["DIFFERENT | another cause"] * 3
        for n in range(2):
            (self.kept() / "premise.md").write_text(f"PREMISE: cause {n}\n")
            run = self.rework(run)
            run = self.ran(run, 1)  # the red run is kept, so this is the green one
        self.assertEqual((run.status, run.current["id"]), ("parked", "qa"))
        self.assertIn("after 2 rounds", run.reason)

    def test_a_test_that_isnt_landed_goes_back(self):
        run = self.ran(self.ran(self.rework(self.review()), 1), 0)
        self.assertEqual(run.current["id"], "implement")
        self.assertIn(f"F1: the test isn't at `{PATH}`.", self.report())

    def test_a_weaker_landed_copy_is_shown_to_the_re_review(self):
        self.land("def test_lines(): pass\n")
        run = self.ran(self.ran(self.rework(self.review()), 1), 0)
        self.assertEqual(run.current["id"], "ai-review")
        self.assertIn("+def test_lines(): pass", self.report())

    def test_a_disputed_finding_is_not_run_that_round_and_is_required_next(self):
        run = self.rework(self.review(), "## Disputed\n\n- F1: the caller keeps them\n")
        self.assertEqual((run.current["id"], self.tools.commands), ("ai-review", []))
        self.assertIn("disputes the finding", self.report())
        run = self.finish_agent(run, run.step_agent, "ai-review", PROSE)  # still open, its lines not repeated
        self.assertEqual(self.rework(run).phase, "proof-red-F1")

    def test_a_test_run_with_no_readable_exit_parks_with_the_files_back(self):
        run = self.rework_and_land(self.review())
        self.tools.dead.add(4242)
        run = self.engine.advance(run)
        self.assertEqual((run.status, run.proof_laid), ("parked", False))

    def another(self, fid):
        """A blocking finding with a test of its own, and its copy."""
        copy = self.kept() / "finding-tests" / fid / f"tests/test_{fid}.py"
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_text(COPY)
        return f"### {fid} blocking: Another\n\nIn b.py:1.\n\nTest: tests/test_{fid}.py\nFiles: tests/test_{fid}.py\n\n"

    def held(self):
        return set(json.loads((self.kept() / "finding-tests.json").read_text()))

    def test_a_dropped_finding_hands_on_no_test(self):
        self.tools.replies = ["F1 | DROP | the caller keeps them\nF2 | KEEP | real"]
        self.review(also=["F2"])
        self.assertEqual(self.held(), {"F2"})

    def test_a_later_review_hands_on_new_tests_and_none_for_a_repeat(self):
        run = self.rework(self.review(PROSE))
        (self.tools.work / "a.py").parent.mkdir(exist_ok=True)
        (self.tools.work / "a.py").write_text("kept\n")
        run = self.finish_agent(run, run.step_agent, "ai-review", "## Findings\n\n### F2 blocking: New\n\n## Addressed\n\n- F1 fixed: a.py\n\nVERDICT: CHANGES_NEEDED\n")
        run = self.rework(run)
        self.finish_agent(run, run.step_agent, "ai-review", TESTED.replace("VERDICT", self.another("F3") + "VERDICT"))
        self.assertEqual(self.held(), {"F3"})

    def test_the_tests_run_after_a_passing_qa_command_under_one_verdict(self):
        run = self.rework_and_land(self.review_past_qa())
        run = self.ran_qa(run, 0)
        self.assertEqual((run.current["id"], run.phase), ("qa", "proof-red-F1"))
        self.ran(self.ran(run, 1), 0)
        done = [e["verdict"] for e in self.engine.store.events(run) if e["type"] == "step" and e["step"] == "qa" and e["state"] == "done"]
        self.assertEqual(done, ["PASS", "PASS"])  # one for each round

    def test_a_failed_qa_command_goes_back_without_running_the_tests(self):
        run = self.ran_qa(self.rework_and_land(self.review_past_qa()), 1)
        self.assertEqual(run.current["id"], "implement")
        self.assertEqual(self.tools.commands, ["make", "make"])

    def ran_qa(self, run, code):
        (self.kept() / "qa.exit").write_text(f"{code}\n")
        return self.engine.advance(run)

    def review_past_qa(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, commands={"qa": "make", "test": "pytest"})
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run = self.ran_qa(self.finish_agent(run, run.step_agent, "implement"), 0)
        self.another("F1")
        self.copy = self.kept() / "finding-tests" / "F1" / PATH
        self.copy.write_text(COPY)
        return self.finish_agent(run, run.step_agent, "ai-review", TESTED)

    def test_a_prose_finding_writes_nothing_new(self):
        run = self.rework(self.review(PROSE, copy=None))
        self.assertEqual(run.current["id"], "ai-review")
        self.assertEqual(sorted(p.name for p in self.kept().glob("finding*")), ["findings.json"])

    def test_a_test_with_no_copy_is_judged_as_prose(self):
        run = self.rework(self.review(copy=None))
        self.assertEqual(run.current["id"], "ai-review")
        self.assertIn("no readable copy", self.report())
        self.assertEqual(json.loads((self.kept() / "finding-tests.json").read_text())["F1"]["test"], "tests/test_f1.py::test_lines")

    def assert_no_copy_is_left_to_hand_on(self):
        self.assertFalse((self.kept() / "finding-tests").exists())

    def test_a_restart_leaves_the_next_review_none_of_the_last_ones_tests(self):
        self.ran(self.ran(self.rework_and_land(self.review()), 1), 0)
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, commands={"test": "pytest"}, restart=True)
        self.assertFalse((self.kept() / "finding-tests.json").exists())
        self.assertFalse((self.kept() / "finding-tests.md").exists())
        self.assert_no_copy_is_left_to_hand_on()
        run = self.finish_agent(run, run.step_agent or run.agent, "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "implement")
        self.finish_agent(run, run.step_agent, "ai-review", TESTED)  # the same id and path, and no copy written
        self.assertIn("no readable copy", json.loads((self.kept() / "finding-tests.json").read_text())["F1"]["problem"])

    def test_a_passing_review_leaves_no_copy_behind(self):
        run = self.ran(self.ran(self.rework_and_land(self.review()), 1), 0)
        self.finish_agent(run, run.step_agent, "ai-review", "## Addressed\n\n- F1 fixed: tests/test_f1.py\n\nVERDICT: PASS\n")
        self.assertFalse((self.kept() / "finding-tests.json").exists())
        self.assert_no_copy_is_left_to_hand_on()

    def test_a_dropped_findings_copy_is_not_kept(self):
        self.tools.replies = ["F1 | DROP | the caller keeps them\nF2 | KEEP | real"]
        self.review(also=["F2"])
        self.assertEqual([p.name for p in (self.kept() / "finding-tests").iterdir()], ["F2"])

    def test_passing_the_review_by_hand_forgets_its_tests(self):
        run = self.ran(self.ran(self.rework_and_land(self.review()), 1), 0)
        run = self.finish_agent(run, run.step_agent, "ai-review", "no verdict")
        run = self.finish_agent(run, run.step_agent, "ai-review", "no verdict")  # the ask for one came first
        self.assertEqual((run.status, run.current["id"]), ("parked", "ai-review"))
        self.engine.accept(run)
        self.assertFalse((self.kept() / "finding-tests.json").exists())
        self.assert_no_copy_is_left_to_hand_on()

    def test_a_self_review_rework_forgets_the_tests(self):
        run = self.finish_agent(self.to_verify(), "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        self.another("F1")
        (self.kept() / "finding-tests.json").write_text(json.dumps({"F1": {"test": "t", "problem": "p"}}))
        (self.kept() / "rework.md").write_text("Rename x to y.")
        run = self.engine.rework(run)
        self.assertEqual(run.current["id"], "implement")
        self.assertFalse((self.kept() / "finding-tests.json").exists())
        self.assert_no_copy_is_left_to_hand_on()

    def test_a_finding_test_run_is_not_trusted_if_files_under_it_changed(self):
        run = self.ran(self.rework_and_land(self.review()), 1)
        self.tools.edited_under = [("a.py", "abc123")]
        run = self.ran(run, 0)
        self.assertEqual((run.status, run.proof_laid), ("parked", False))
        self.assertIn("green-F1 run can't be trusted", run.reason)

    def test_the_rework_of_a_red_test_is_a_fix_on_a_stated_premise(self):
        run = self.ran(self.ran(self.rework_and_land(self.review()), 1), 1)
        self.assertEqual(run.current["id"], "implement")
        (self.kept() / "premise.md").write_text("PREMISE: the first cause\n")
        run = self.rework(run)
        self.assertEqual(run.premises["implement"][-1], {"sender": "qa", "premise": "the first cause"})

    def test_the_board_shows_the_finding_tests_output(self):
        run = self.rework_and_land(self.review())
        (self.kept() / f"{run.phase}.log").write_text("collected 1 item\n")
        shown = Board(self.engine, {"repos": {}}, lambda: 0.0).alive(run, 80)
        self.assertIn("collected 1 item", " ".join(line.text for line in shown))


if __name__ == "__main__":
    unittest.main()
