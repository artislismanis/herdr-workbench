import isolation  # noqa: F401
import json
import os
import shutil
import unittest
from unittest import mock

from fakes import Case, Ticket, edited, to_draft
from workshop.engine_base import CI_SETTLE, Park
from workshop.pipeline import load, prompt_text

WEAKENED = {
    "skip": "@unittest.skip('later')",
    "xfail": "@unittest.expectedFailure",
    "retry": "@flaky",
    "sleep": "time.sleep(1)",
}


PASSING = "| Keeps the lines | pass | `test_keeps` |\n| Says so | unverified | — |"
REVIEW = "## Findings\n\n## Needs you\n\nVERDICT: PASS\n"


TEST = "\n\n## Regression test\n\nTest: tests/test_a.py::test_keeps\nFiles: tests/test_a.py"


def built(rows=PASSING, regression=""):
    return f"## Acceptance criteria\n\n| Criterion | Status | Evidence |\n|---|---|---|\n{rows}{regression}\n\n## How to revert\n\nRevert the squash commit.\n"


class Table(Case):
    def to_proof(self, report=None):
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft("proof"), self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        return self.finish_agent(run, run.step_agent, "implement", built() if report is None else report)

    def file(self, name):
        return (self.kept() / name).read_text(encoding="utf-8")

    def sent_back(self, rows):
        """What the proof said, having sent this table's report back to the builder."""
        run = self.to_proof(built(rows))
        self.assertEqual((run.current["id"], run.status), ("implement", "running"))
        self.assertIn("The proof of the change didn't stand", self.tools.prompts[-1][1])
        self.assertIn(str(self.kept() / "proof.md"), self.tools.prompts[-1][1])
        self.assertIn("VERDICT: FAILED", self.file("proof.md"))
        return self.file("proof.md")

    def test_a_report_without_the_table_is_sent_back(self):
        run = self.to_proof("Done.")
        self.assertEqual(run.current["id"], "implement")
        self.assertIn("has no table", self.file("proof.md"))
        self.assertFalse((self.kept() / "evidence.md").exists())

    def test_a_fail_row_is_sent_back_and_parks_after_two_rounds(self):
        failing = "| Keeps the lines | fail | `test_keeps` |"
        self.assertIn("Keeps the lines: the row says fail.", self.sent_back(failing))
        run = self.engine.store.load("repo", "DE-1")
        run = self.finish_agent(run, run.step_agent, "implement", built(failing))
        run = self.finish_agent(run, run.step_agent, "implement", built(failing))
        self.assertEqual((run.status, run.current["id"]), ("parked", "proof"))
        self.assertIn("after 2 rounds", run.reason)

    def test_a_pass_with_no_evidence_is_sent_back(self):
        self.assertIn("Keeps the lines: a pass needs evidence.", self.sent_back("| Keeps the lines | pass | — |"))

    def test_an_unknown_status_is_sent_back(self):
        self.assertIn("the status is done", self.sent_back("| Keeps the lines | done | `test_keeps` |"))

    def test_a_good_table_moves_on_with_evidence_and_no_verdicts(self):
        run = self.to_proof()
        self.assertEqual(run.current["id"], "ai-review")
        self.assertIn("Result: the acceptance criteria table stands.", self.file("proof.md"))
        evidence = self.file("evidence.md")
        self.assertIn("| Keeps the lines | `test_keeps` |", evidence)
        self.assertIn("| Says so | none given |", evidence)
        self.assertNotRegex(evidence, r"\|\s*(pass|fail|unverified)\s*\|")
        self.assertNotIn("Status", evidence)
        self.assertIn("evidence.md", self.tools.prompts[-1][1])
        logged = [e for e in self.engine.store.events(run) if e["type"] == "proof"]
        self.assertEqual([e["unverified"] for e in logged], [1])

    def test_an_unverified_row_is_shown_to_you_once_and_sends_nothing_back(self):
        run = self.to_proof()
        run = self.finish_agent(run, run.step_agent, "ai-review", REVIEW)
        review = self.file("ai-review.md")
        self.assertIn("- Unverified: Says so", review)
        self.assertNotIn("Unverified: Keeps the lines", review)
        self.assertTrue(review.rstrip().endswith("VERDICT: PASS"))
        self.engine._say_unverified(run, next(s for s in run.pipeline["steps"] if s["id"] == "ai-review"))
        self.assertEqual(self.file("ai-review.md"), review)
        self.assertIn("- Unverified: Says so", self.engine.handover(run))
        self.assertEqual((run.status, self.tools.created), ("done", 1))

    def test_a_re_review_gets_the_disputes_without_the_verdicts(self):
        run = self.to_proof()
        blocking = "## Findings\n\n### F1 blocking: Lines are lost\n\nVERDICT: CHANGES_NEEDED\n"
        run = self.finish_agent(run, run.step_agent, "ai-review", blocking)
        self.assertFalse((self.kept() / "disputed.md").exists())
        run = self.finish_agent(run, run.step_agent, "implement", built() + "\n## Disputed\n\n- F1: the caller keeps them\n")
        self.assertEqual(run.current["id"], "ai-review")
        self.assertEqual(self.file("disputed.md"), "## Disputed\n\n- F1: the caller keeps them\n")
        sent = self.tools.prompts[-1][1]
        self.assertIn(str(self.kept() / "disputed.md"), sent)
        self.assertNotIn("implement.md", sent)

    def disputing(self, said):
        """A run with a security step too, whose builder has answered ai-review's blocking finding with these disputes."""
        pipeline = to_draft("proof")
        pipeline["steps"].insert(-1, {"id": "security", "kind": "agent", "prompt": "security.md"})
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "implement", built())
        run = self.finish_agent(run, run.step_agent, "ai-review", "## Findings\n\n### F1 blocking: Lines are lost\n\nVERDICT: CHANGES_NEEDED\n")
        return self.finish_agent(run, run.step_agent, "implement", built() + f"\n## Disputed\n\n{said}\n")

    def test_a_dispute_of_another_steps_finding_never_reaches_the_re_review(self):
        run = self.disputing("- F1 from security: not reachable")
        self.assertFalse((self.kept() / "disputed.md").exists())
        run = self.finish_agent(run, run.step_agent, "ai-review", "## Findings\n\n### F2 blocking: Still\n\nVERDICT: CHANGES_NEEDED\n")
        self.finish_agent(run, run.step_agent, "implement", built() + "\n## Disputed\n\n- F1 from security: not reachable\n- F2 from ai-review: the caller keeps them\n")
        self.assertEqual(self.file("disputed.md"), "## Disputed\n\n- F2 from ai-review: the caller keeps them\n")

    def test_a_dispute_that_doesnt_clearly_name_another_step_is_kept(self):
        said = "\n".join(f"- F{n} from {who}: the caller keeps them" for n, who in enumerate(("ai review", "the ai-review step", "aireview", "AI review", "`ai-review`", "security-review"), 1))
        self.disputing(said)
        self.assertEqual(self.file("disputed.md"), f"## Disputed\n\n{said}\n")

    def test_another_steps_dispute_takes_its_indented_lines_with_it(self):
        self.disputing("- F1 from ai-review: the caller keeps them\n  in a list.\n- F1 from `Security`: not reachable:\n  nothing calls it.\n\n  - not even the tests.\n- F2: it's sorted")
        self.assertEqual(self.file("disputed.md"), "## Disputed\n\n- F1 from ai-review: the caller keeps them\n  in a list.\n- F2: it's sorted\n")

    def test_the_reviewer_gets_the_departures_without_the_verdicts(self):
        said = "\n## Departures\n\n- S3: a second parser, because the first can't stream.\n"
        run = self.to_proof(built() + said)
        self.assertEqual(self.file("departures.md"), said.lstrip())
        self.assertNotIn("implement.md", self.tools.prompts[-1][1])
        run = self.finish_agent(run, run.step_agent, "ai-review", "## Findings\n\n### F1 blocking: Lines are lost\n\nVERDICT: CHANGES_NEEDED\n")
        (self.kept() / "departures.md").write_text("Stale.")
        run = self.finish_agent(run, run.step_agent, "implement", built() + said.replace("S3", "S2"))
        self.assertEqual(run.current["id"], "ai-review")
        self.assertIn("- S2:", self.file("departures.md"))
        run = self.finish_agent(run, run.step_agent, "ai-review", "## Findings\n\n### F1 blocking: Lines are lost\n\nVERDICT: CHANGES_NEEDED\n")
        self.finish_agent(run, run.step_agent, "implement", built())
        self.assertFalse((self.kept() / "departures.md").exists())

    def test_the_reviewer_gets_a_departure_from_the_plan_word_for_word(self):
        said = "\n## Departures\n\n- The plan said to keep a second list.\n  I filtered the first one instead:\n  - a second list can drift from it.\n"
        self.to_proof(built() + said)
        self.assertEqual(self.file("departures.md"), said.lstrip())

    def test_a_ci_fix_round_is_told_to_keep_the_table(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft("proof", "ci"), self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "implement", built())
        run = self.finish_agent(run, run.step_agent, "ai-review", REVIEW)
        self.tools.ci = [{"name": "test", "state": "FAILURE", "link": "https://ci.test/1"}]
        self.now += CI_SETTLE + 1
        run = self.engine.advance(run)
        self.assertEqual(run.current["id"], "implement")
        sent = self.tools.prompts[-1][1]
        self.assertIn("has `## Acceptance criteria` and `## How to revert`, both sections too", sent)
        self.assertIn(str(self.kept() / "implement-1.md"), sent)  # the report it carries them over from
        run = self.finish_agent(run, run.step_agent, "implement", built() + "\nVERDICT: RERUN\n")
        self.assertNotEqual(run.current["id"], "implement")
        self.assertNotIn("proof", run.loops)
        self.assertEqual(len([e for e in self.engine.store.events(run) if e["type"] == "proof"]), 2)

    def test_the_copilot_fix_is_told_to_keep_the_table(self):
        self.assertIn("has `## Acceptance criteria` and `## How to revert`, both sections too", prompt_text("fix-copilot.md"))

    def test_a_parked_proof_can_be_passed_by_hand(self):
        run = self.to_proof("Done.")
        run = self.finish_agent(run, run.step_agent, "implement", "Done.")
        run = self.finish_agent(run, run.step_agent, "implement", "Done.")
        self.assertEqual((run.status, run.current["id"]), ("parked", "proof"))
        self.assertEqual(self.engine.accept(run).current["id"], "ai-review")


class Weakened(Case):
    def to_proof(self, *kept, bug="no"):
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft("proof", *kept), self.source, commands={"test": 'pytest "$TEST"'})
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", f"Bug: {bug}\nVERDICT: READY\n")
        return self.finish_agent(run, run.step_agent, "implement", built(regression=TEST))

    def assert_sent_back(self, run, line):
        self.assertEqual((run.current["id"], run.status), ("implement", "running"))
        self.assertIn("The proof of the change didn't stand", self.tools.prompts[-1][1])  # fix-proof.md
        self.assertIn(f"`{line}`", (self.kept() / "proof.md").read_text(encoding="utf-8"))

    def test_each_weakening_sends_the_work_back(self):
        for kind, line in WEAKENED.items():
            with self.subTest(kind=kind):
                self.setUp()
                self.tools.test_diff = edited(line)
                self.assert_sent_back(self.to_proof(), line)
                self.assertIn(f"tests/test_a.py: {kind} added to an existing test", (self.kept() / "proof.md").read_text(encoding="utf-8"))

    def test_each_weakening_blocks_a_bug_before_any_test_runs(self):
        for kind, line in WEAKENED.items():
            with self.subTest(kind=kind):
                self.setUp()
                self.tools.test_diff = edited(line)
                self.assert_sent_back(self.to_proof(bug="yes"), line)
                self.assertEqual((self.tools.commands, self.tools.laid), ([], []))

    def test_a_passed_line_stays_passed_after_a_ci_fix_and_a_new_one_doesnt(self):
        line = WEAKENED["sleep"]
        self.tools.test_diff = edited(line)
        run = self.to_proof("ci")
        run = self.finish_agent(run, run.step_agent, "implement", built())
        run = self.finish_agent(run, run.step_agent, "implement", built())
        self.assertEqual((run.status, run.current["id"]), ("parked", "proof"))
        run = self.engine.accept(run)
        self.assertEqual(run.current["id"], "ai-review")

        def ci_fix(run):
            run = self.finish_agent(run, run.step_agent, "ai-review", REVIEW)
            self.tools.ci = [{"name": "test", "state": "FAILURE", "link": "https://ci.test/1"}]
            self.now += CI_SETTLE + 1
            run = self.engine.advance(run)
            self.assertEqual(run.current["id"], "implement")
            return self.finish_agent(run, run.step_agent, "implement", built() + "\nVERDICT: RERUN\n")

        run = ci_fix(run)
        self.assertNotIn(run.current["id"], ("implement", "proof"))
        self.assertEqual([e["state"] for e in self.engine.store.events(run) if e["type"] == "step" and e["step"] == "proof"][-1], "done")
        self.assertEqual(len([e for e in self.engine.store.events(run) if e["type"] == "proof"]), 4)
        for new in (WEAKENED["skip"], line):  # a second copy of the passed line is new too
            with self.subTest(new=new):
                self.setUp()
                self.tools.test_diff = edited(line)
                run = self.to_proof("ci")
                run = self.finish_agent(run, run.step_agent, "implement", built())
                run = self.finish_agent(run, run.step_agent, "implement", built())
                run = self.engine.accept(run)
                self.tools.test_diff = edited(line, new)
                run = ci_fix(run)
                self.assertEqual((run.current["id"], run.status), ("proof", "parked"))  # the pass came after both rounds, so it's yours again
                self.assertEqual(run.flagged_tests, [f"tests/test_a.py: {new}"])


class Proving(Case):
    def setUp(self):
        super().setUp()
        self.marked = False  # the tracker calls it a bug
        self.source.get = lambda key: Ticket(key, "Title", "Body", bug=self.marked)
        self.commands = {"test": 'pytest "$TEST"'}

    def to_proof(self, report=None, bug="yes"):
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft("proof"), self.source, commands=self.commands)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", f"Bug: {bug}\nVERDICT: READY\n")
        return self.finish_agent(run, run.step_agent, "implement", built(regression=TEST) if report is None else report)

    def restart(self, **kwargs):
        return self.engine.start("repo", "DE-1", self.root, "main", to_draft("proof"), self.source, restart=True, commands=self.commands, **kwargs)

    def ran(self, run, side, code, output="ran"):
        """The test command ends, and the next look takes it in."""
        (self.kept() / f"proof-{side}.log").write_text(f"{output}\n", encoding="utf-8")
        (self.kept() / f"proof-{side}.exit").write_text(f"{code}\n", encoding="utf-8")
        return self.engine.advance(run)

    def proved(self, base, head):
        return self.ran(self.ran(self.to_proof(), "base", base), "head", head)

    def past_the_limit(self, run):
        self.now += 45 * 60 + 1
        return self.engine.advance(run)

    def events(self, run, kind):
        return [e for e in self.engine.store.events(run) if e["type"] == kind]

    def file(self, name):
        return (self.kept() / name).read_text(encoding="utf-8")

    def sent_back(self, run):
        """What the proof said, having sent the work back to the builder."""
        self.assertEqual((run.current["id"], run.status), ("implement", "running"))
        self.assertIn("The proof of the change didn't stand", self.tools.prompts[-1][1])
        return self.file("proof.md")


class Bugs(Proving):
    def test_a_bug_without_a_regression_test_blocks_whoever_says_its_a_bug(self):
        for marked, said in ((True, "no"), (False, "yes")):
            with self.subTest(marked=marked, said=said):
                self.setUp()
                self.marked = marked
                self.assertIn("no `## Regression test`", self.sent_back(self.to_proof(built(), bug=said)))
                self.assertEqual("The tracker marks this ticket a bug." in self.file("brief.md"), marked)

    def test_work_that_isnt_a_bug_runs_no_test(self):
        run = self.to_proof(bug="no")
        self.assertEqual(run.current["id"], "ai-review")
        self.assertEqual((self.tools.commands, self.tools.laid), ([], []))

    def test_the_task_list_rewritten_after_the_tasks_step_still_needs_the_proof(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft("proof"), self.source, commands=self.commands)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "Bug: yes\nVERDICT: READY\n")
        (self.kept() / "tasks.md").write_text("Bug: no\nVERDICT: READY\n", encoding="utf-8")
        run = self.finish_agent(run, run.step_agent, "implement", built())
        self.assertIn("no `## Regression test`", self.sent_back(run))

    def test_a_solo_run_proves_its_bug_and_fixes_it_in_the_one_agent(self):
        with mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": str(self.root / "none")}):
            pipeline = load("ticket-solo")
        said = "\n## Departures\n\n- The plan said two lists, and one does it.\n"
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source, commands=self.commands)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "Bug: yes\n\nVERDICT: READY\n")
        self.assertTrue(run.bug)
        self.assertEqual((run.current["id"], run.step_agent, self.tools.started), ("implement", "", ["ws-fd420d-de-1"]))
        run = self.finish_agent(run, "ws-fd420d-de-1", "implement", built(regression=TEST) + said)
        run = self.ran(self.ran(run, "base", 1), "head", 0)
        self.assertEqual(run.current["id"], "ai-review")
        self.assertEqual([(e["bug"], e["skipped"], e["base"], e["head"]) for e in self.events(run, "proof")], [(True, False, "1", "0")])
        self.assertEqual(self.file("departures.md"), said.lstrip())
        run = self.finish_agent(run, run.step_agent, "ai-review", "## Findings\n\n### F1 blocking: Lines are lost\n\nVERDICT: CHANGES_NEEDED\n")
        self.assertEqual((run.current["id"], self.tools.prompts[-1][0]), ("implement", "ws-fd420d-de-1"))

    def test_a_solo_run_gives_each_step_its_own_kind_of_token_in_either_order(self):
        self.tools.read_token = "t"
        with mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": str(self.root / "none")}):
            pipeline = load("ticket-solo")
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source, commands=self.commands)
        self.assertEqual(self.tools.kinds, [("start", False)])  # tasks is read-only in `ticket`, and a builder here
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual(self.tools.started, ["ws-fd420d-de-1"])  # the same kind, so the same agent
        run = self.finish_agent(run, "ws-fd420d-de-1", "implement", built())
        run = self.ran(self.ran(run, "base", 1), "head", 0)
        self.assertEqual((run.current["id"], self.tools.kinds[-1], json.loads(self.tools.local)["env"]), ("ai-review", ("start", True), {"GH_TOKEN": "read"}))
        run = self.finish_agent(run, run.step_agent, "ai-review", "## Findings\n\n### F1 blocking: Lines are lost\n\nVERDICT: CHANGES_NEEDED\n")
        self.assertEqual((run.current["id"], self.tools.kinds[-1], self.tools.started.count("ws-fd420d-de-1")), ("implement", ("start", False), 2))  # the reviewer left the other kind's token in the file
        self.assertEqual(self.tools.local, self.engine.store.read("local-settings.json")[run.worktree]["wrote"])
        self.assertEqual(json.loads(self.tools.local)["env"], {"GH_TOKEN": "build"})

    def test_a_solo_agent_that_started_with_the_read_token_starts_again_once_the_key_is_gone(self):
        self.tools.read_token = "t"
        with mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": str(self.root / "none")}):
            pipeline = load("ticket-solo")
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source, commands=self.commands)
        run.agent_kind = "read"
        self.engine.save(run)
        self.tools.read_token = ""
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual((run.current["id"], self.tools.started, run.agent_kind), ("implement", ["ws-fd420d-de-1"] * 2, ""))

    def test_a_solo_run_tells_the_builder_the_brief_changed_when_work_is_sent_back_after_the_reviewer_saw_the_line(self):
        with mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": str(self.root / "none")}):
            pipeline = load("ticket-solo")
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source, commands=self.commands)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "Bug: yes\n\nVERDICT: READY\n")
        run.brief_changed = True  # set while it builds, as apply does
        self.engine.save(run)
        run = self.finish_agent(run, "ws-fd420d-de-1", "implement", built(regression=TEST))
        run = self.ran(self.ran(run, "base", 1), "head", 0)
        self.assertEqual(run.current["id"], "ai-review")
        self.assertIn("brief.md` changed", (self.kept() / "prompt-ai-review-1.md").read_text(encoding="utf-8"))
        self.assertTrue(self.engine.store.load("repo", "DE-1").brief_changed)  # the agent that read the old brief hasn't been told
        run = self.finish_agent(run, run.step_agent, "ai-review", "## Findings\n\n### F1 blocking: Lines are lost\n\nVERDICT: CHANGES_NEEDED\n")
        self.assertEqual(run.current["id"], "implement")
        self.assertIn("brief.md` changed", (self.kept() / "prompt-implement-2.md").read_text(encoding="utf-8"))
        self.assertFalse(self.engine.store.load("repo", "DE-1").brief_changed)

    def test_a_tasks_step_passed_by_hand_still_says_its_a_bug(self):
        run = self.start()
        (self.kept() / "tasks.md").write_text("Bug: yes\n", encoding="utf-8")
        self.tools.statuses["ws-fd420d-de-1"] = "idle"
        run = self.engine.advance(run)  # asks for the verdict line first
        self.tools.statuses["ws-fd420d-de-1"] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(run.status, "parked")
        self.assertTrue(self.engine.accept(run).bug)

    def test_a_redo_from_after_the_tasks_still_needs_the_proof(self):
        self.to_proof()
        run = self.restart(at=1)
        self.assertEqual((run.bug, run.current["id"]), (True, "implement"))
        run = self.finish_agent(run, run.step_agent or run.agent, "implement", built())
        self.assertIn("no `## Regression test`", self.sent_back(run))

    def test_a_listed_file_that_isnt_there_blocks(self):
        self.tools.missing = ["tests/test_a.py"]
        self.assertIn("lists tests/test_a.py", self.sent_back(self.to_proof()))
        self.assertEqual(self.tools.laid, [])

    def test_a_file_of_yours_where_the_base_has_one_stops_the_run_before_anything_is_laid(self):
        self.tools.blocked = ["config.json"]
        run = self.to_proof()
        self.assertEqual((run.status, run.proof_laid, self.tools.laid, self.tools.commands), ("parked", False, [], []))
        self.assertIn("config.json", run.reason)
        self.tools.blocked = []
        self.assertEqual(self.engine.retry(run).phase, "proof-base")

    def test_red_at_the_base_and_green_with_the_change_passes(self):
        run = self.to_proof()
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

    def test_a_report_rewritten_during_the_base_run_cant_swap_the_test(self):
        run = self.to_proof()
        other = "\n\n## Regression test\n\nTest: tests/test_b.py::other\nFiles: tests/test_b.py"
        (self.kept() / "implement.md").write_text(built(regression=other), encoding="utf-8")
        self.ran(self.ran(run, "base", 1), "head", 0)
        self.assertEqual([env["TEST"] for env in self.tools.envs], ["tests/test_a.py::test_keeps"] * 2)
        proof = self.file("proof.md")
        self.assertIn("TEST=tests/test_a.py::test_keeps", proof)
        self.assertNotIn("test_b", proof)

    def test_green_at_the_base_blocks(self):
        self.assertIn("proves nothing", self.sent_back(self.proved(0, 0)))

    def test_red_with_the_change_blocks(self):
        self.assertIn("fails, with exit code 2", self.sent_back(self.proved(1, 2)))

    def test_a_base_run_past_its_limit_is_red_and_marked_so(self):
        run = self.past_the_limit(self.to_proof())
        self.assertEqual((run.phase, self.tools.stopped), ("proof-head", [4242]))
        run = self.ran(run, "head", 0)
        self.assertIn("ran past its time limit at the base", self.file("proof.md"))
        self.assertEqual(self.events(run, "proof")[0]["base"], "timeout")

    def test_a_base_run_that_was_killed_isnt_counted_red(self):
        run = self.to_proof()
        self.tools.dead = {4242}
        run = self.past_the_limit(run)
        self.assertEqual((run.status, run.proof_laid, self.tools.laid[-1], self.tools.stopped), ("parked", False, "head-tree", []))
        self.assertIn("ended without a readable exit code", run.reason)
        self.tools.dead = set()
        self.assertEqual(self.engine.retry(run).phase, "proof-base")

    def test_an_exit_file_with_no_code_in_it_is_never_a_result(self):
        for side in ("base", "head"):
            for said in ("", "\0\0"):
                with self.subTest(side=side, said=said):
                    self.setUp()
                    run = self.to_proof()
                    if side == "head":
                        run = self.ran(run, "base", 1)
                    (self.kept() / f"proof-{side}.exit").write_text(said, encoding="utf-8")
                    run = self.engine.advance(run)  # the command is still there, so it may be mid-write
                    self.assertEqual((run.status, run.phase), ("running", f"proof-{side}"))
                    self.tools.dead = {4242}
                    run = self.engine.advance(run)
                    self.assertEqual((run.status, run.proof_laid, self.tools.laid[-1]), ("parked", False, "head-tree"))
                    self.assertIn("without a readable exit code", run.reason)

    def test_an_exit_file_still_empty_past_the_limit_isnt_a_timeout(self):
        run = self.to_proof()
        (self.kept() / "proof-base.exit").write_text("", encoding="utf-8")
        run = self.past_the_limit(run)
        self.assertEqual((run.status, self.tools.stopped, len(self.tools.commands)), ("parked", [4242], 1))

    def test_a_base_result_emptied_during_the_head_run_parks(self):
        run = self.ran(self.to_proof(), "base", 0)
        (self.kept() / "proof-base.exit").write_text("", encoding="utf-8")
        run = self.ran(run, "head", 0)
        self.assertEqual((run.status, run.current["id"]), ("parked", "proof"))
        self.assertIn("base run no longer has a readable exit code", run.reason)

    def test_the_repos_qa_minutes_limit_each_run(self):
        self.engine.qa_minutes_for = lambda run: 90
        self.to_proof()
        self.assertEqual(self.tools.limits[-1][0], 90 * 60)

    def test_without_a_test_command_the_proof_is_unverified_and_the_run_goes_on(self):
        def no_git(*args):
            raise AssertionError("no git work without a test command")

        self.commands, self.tools.proof_snapshot = {}, no_git  # the base and its trees are only made from a snapshot
        run = self.to_proof(built())  # no regression test is asked for either
        self.assertEqual(run.current["id"], "ai-review")
        self.assertEqual((self.tools.commands, self.tools.laid), ([], []))
        self.assertIn("Result: unverified", self.file("proof.md"))
        self.assertIn("Result: unverified", self.file("evidence.md"))  # the reviewer is told no test ran
        self.assertTrue(self.events(run, "proof")[0]["skipped"])
        self.assertIn("UNVERIFIED", [e.get("verdict") for e in self.events(run, "step")])
        run = self.finish_agent(run, run.step_agent, "ai-review", REVIEW)
        review = self.file("ai-review.md")
        self.assertIn("- Unverified: Says so", review)
        self.assertIn("proof didn't run", review)
        handover = self.engine.handover(run)
        self.assertIn("- Unverified: Says so", handover)
        self.assertIn("- Unverified: the bug's red-to-green proof didn't run", handover)

    def test_a_bad_table_is_still_sent_back_without_a_test_command(self):
        self.commands = {}
        run = self.to_proof("Done.")
        self.assertIn("has no table", self.sent_back(run))
        self.assertIn("FAILED", [e.get("verdict") for e in self.events(run, "step")])

    def test_the_shipped_proof_step_sends_a_failure_to_the_builder(self):
        self.assertEqual(next(s for s in load("ticket")["steps"] if s["id"] == "proof")["then"]["FAILED"]["goto"], "implement")


WRONG = "ERROR: nope (unittest.loader._FailedTest.nope)\nAttributeError: no attribute 'nope'\n\nRan 1 test in 0.000s\n\nFAILED (errors=1)"
UNFOUND = "ERROR: not found: /w/tests/test_a.py::nope\n\nno tests ran in 0.01s"
ASKED = "couldn't find or import the regression test"


class WrongName(Proving):
    """A regression test by a name the runner can't find costs one question, and no second qa."""

    def setUp(self):
        super().setUp()
        self.commands = {"test": 'python3 -m unittest "$TEST"', "qa": "make qa"}
        self.tools.tree = "built"
        self.tools.proof_snapshot = lambda work: self.tools.tree

    def qa_passed(self, run):
        self.assertEqual((run.current["id"], run.phase), ("qa", "prompted"))
        (self.kept() / "qa.exit").write_text("0\n", encoding="utf-8")
        return self.engine.advance(run)

    def headed(self, run, output=WRONG, base=1):
        return self.ran(self.ran(run, "base", base), "head", 1, output)

    def rebuilt(self, run):
        return self.finish_agent(run, run.step_agent, "implement", built(regression=TEST))

    def qa_runs(self):
        return self.tools.commands.count("make qa")

    def asked(self, output=WRONG):
        run = self.headed(self.qa_passed(self.to_proof()), output)
        self.assertEqual((run.current["id"], run.status), ("implement", "running"))
        self.assertIn(ASKED, self.tools.prompts[-1][1])
        return run

    def test_the_builder_is_asked_for_the_name_alone(self):
        for output in (WRONG, UNFOUND):
            with self.subTest(output=output):
                self.setUp()
                run = self.asked(output)
                sent = self.tools.prompts[-1][1]
                self.assertIn(str(self.kept() / "proof.md"), sent)
                self.assertIn("such as `test_x.Class.test_y`", sent)
                self.assertIn("implement-1.md", sent)
                self.assertNotIn("The proof of the change didn't stand", sent)
                self.assertNotIn("proof", run.loops)

    def test_a_right_name_with_no_file_change_passes_on_one_qa(self):
        run = self.rebuilt(self.asked())
        self.assertEqual((run.current["id"], run.phase), ("proof", "proof-base"))
        run = self.ran(self.ran(run, "base", 1), "head", 0)
        self.assertEqual((run.current["id"], self.qa_runs(), run.name_asked), ("ai-review", 1, False))
        self.assertEqual([e["verdict"] for e in self.events(run, "step") if e["step"] == "qa" and e["state"] == "done"], ["PASS", "SKIPPED"])

    def test_a_changed_file_means_qa_again_before_proof(self):
        run = self.asked()
        self.tools.tree = "changed"
        run = self.qa_passed(self.rebuilt(run))
        self.assertEqual((run.current["id"], run.phase, self.qa_runs()), ("proof", "proof-base", 2))

    def test_a_test_that_is_found_and_fails_goes_back_through_qa(self):
        run = self.headed(self.qa_passed(self.to_proof()), "AssertionError: lost a line")
        self.sent_back(run)
        run = self.qa_passed(self.rebuilt(run))
        self.assertEqual((run.current["id"], self.qa_runs(), run.loops["proof"]), ("proof", 2, 1))

    def test_another_problem_keeps_the_failed_route(self):
        self.sent_back(self.headed(self.qa_passed(self.to_proof()), base=0))

    def test_a_second_wrong_name_takes_the_failed_route_whatever_it_touched(self):
        for tree in ("built", "changed"):
            with self.subTest(tree=tree):
                self.setUp()
                run = self.asked()
                self.tools.tree = tree
                run = self.rebuilt(run)
                if tree == "changed":
                    run = self.qa_passed(run)
                run = self.headed(run)
                self.sent_back(run)
                self.assertNotIn(ASKED, self.tools.prompts[-1][1])
                self.assertEqual(run.loops["proof"], 1)

    def test_each_build_round_gets_one_question_and_both_failed_rounds(self):
        run = self.qa_passed(self.to_proof())
        for failed in range(3):
            run = self.headed(run)
            self.assertIn(ASKED, self.tools.prompts[-1][1])
            run = self.headed(self.rebuilt(run))
            if failed < 2:
                self.sent_back(run)
                self.tools.tree = f"fixed{failed}"
                run = self.qa_passed(self.rebuilt(run))
        self.assertEqual((run.status, run.current["id"]), ("parked", "proof"))
        self.assertIn("after 2 rounds", run.reason)

    def test_a_retry_or_an_answer_ends_the_name_round(self):
        for act in (self.engine.retry, self.engine.answer):
            with self.subTest(act=act.__name__):
                self.setUp()
                run = self.asked()
                run.status, run.reason = "parked", "Stopped."
                self.engine.store.save(run)
                run = getattr(self.engine, act.__name__)(run, "go on")
                self.assertEqual((run.name_asked, run.name_tree), (False, ""))

    def test_a_proof_step_that_only_parks_still_parks(self):
        run = self.qa_passed(self.to_proof())
        next(s for s in run.pipeline["steps"] if s["id"] == "proof").pop("then")
        run = self.headed(run)
        self.assertEqual((run.status, run.current["id"]), ("parked", "proof"))

    def test_the_implement_prompt_gives_an_example_only_where_the_command_shows_the_form(self):
        for command, example in (
            ('cd x && PYTHONPATH=.:tests python3 -m unittest "$TEST"', "test_x.Class.test_y"),
            ("uv run pytest ${TEST}", "tests/test_x.py::test_y"),
            ('npm test -- "$TEST"', ""),
            ('pytest "tests/$TEST"', ""),
            ('pytest -k "$TEST"', ""),
            ('pytest -m "$TEST"', ""),
            ('python3 -m unittest discover -p "$TEST"', ""),
        ):
            with self.subTest(command=command):
                self.setUp()
                self.commands = {"test": command}
                self.to_proof()
                sent = next(text for _, text in self.tools.prompts if "Build the change" in text)
                self.assertIn(f"The command is `{command}`", sent)
                self.assertEqual(f"such as `{example}`. The command" in sent, bool(example))
                self.assertEqual("test_x" in sent, bool(example))
                self.assertNotIn("test_keeps_lines", sent)


class Interrupted(Proving):
    """The base's files never outlive the base run, whatever stops it."""

    def unrestored(self):
        """A run parked with the base's files still laid, as putting them back failed."""
        run = self.to_proof()
        self.tools.lay_fails = True
        run = self.ran(run, "base", 1)
        self.tools.lay_fails = False
        return run

    def test_a_look_while_the_base_run_goes_on_leaves_it_be(self):
        run = self.to_proof()
        run = self.fresh_engine().advance(run)
        self.assertEqual((run.phase, run.proof_laid, self.tools.laid), ("proof-base", True, ["base-tree"]))

    def test_the_tests_pid_is_saved_as_soon_as_it_starts(self):
        logged = self.engine.store.event

        def dies(run, kind, **fields):
            if run.phase == "proof-base":
                raise KeyboardInterrupt  # the tick is killed just after the test began
            logged(run, kind, **fields)

        self.engine.store.event = dies
        with self.assertRaises(KeyboardInterrupt):
            self.to_proof()
        run = self.engine.store.load("repo", "DE-1")
        self.assertEqual((run.phase, run.command_pid, run.proof_laid), ("proof-base", 4242, True))

    def test_a_tick_that_died_before_the_test_began_puts_the_files_back_first(self):
        run = self.to_proof()
        run.phase, run.command_pid = "", 0
        run = self.fresh_engine().advance(run)
        self.assertEqual(self.tools.laid, ["base-tree", "head-tree", "base-tree"])
        self.assertEqual(run.phase, "proof-base")

    def test_a_run_that_changes_files_parks_with_both_trees(self):
        run = self.to_proof()
        self.tools.proof_trees, self.tools.touched_files = ["other-tree"], ["coverage.xml"]
        run = self.ran(run, "base", 1)
        self.assertEqual((run.status, run.proof_laid), ("parked", False))
        for words in ("coverage.xml", "head-tree", "other-tree", "git show head-tree:<path>", "would land in the PR"):
            self.assertIn(words, run.reason)

    def test_an_edit_made_while_the_base_was_laid_parks_and_names_where_its_kept(self):
        for dead in (set(), {4242}):
            with self.subTest(dead=dead):
                self.setUp()
                run = self.to_proof()
                self.tools.edited_under, self.tools.dead = [("add.py", "1a2b3c"), ("gone.txt", "")], dead
                run = self.past_the_limit(run) if dead else self.ran(run, "base", 1)
                self.assertEqual((run.status, run.proof_laid, self.tools.laid[-1], len(self.tools.commands)), ("parked", False, "head-tree", 1))
                for words in ("add.py (blob 1a2b3c)", "gone.txt (gone)", "git cat-file -p <blob> > <path>"):
                    self.assertIn(words, run.reason)

    def test_a_stop_during_the_base_run_puts_the_files_back_and_a_pass_moves_on_with_them(self):
        def fails(pid):
            raise OSError("not allowed")

        run = self.to_proof()
        self.tools.stop_command = fails  # past its limit, and it can't be stopped
        run = self.past_the_limit(run)
        self.assertEqual((run.status, run.proof_laid, self.tools.laid[-1]), ("parked", True, "base-tree"))
        del self.tools.stop_command
        run = self.engine.accept(run)
        self.assertEqual((run.current["id"], run.proof_laid, self.tools.laid[-1], self.tools.stopped), ("ai-review", False, "head-tree", [4242]))

    def test_an_error_mid_proof_puts_the_files_back_before_parking(self):
        def fails(*args, **kwargs):
            raise OSError("no sh")

        self.tools.start_command = fails
        run = self.to_proof()
        self.assertEqual((run.status, run.proof_laid, self.tools.laid), ("parked", False, ["base-tree", "head-tree"]))

    def test_files_that_cant_be_put_back_are_never_read_or_committed(self):
        run = self.to_proof()
        self.tools.lay_fails = True
        run = self.ran(run, "base", 1)
        self.assertEqual((run.status, run.proof_laid), ("parked", True))
        self.assertIn("git checkout head-tree -- .", run.reason)
        with self.assertRaises(Park):
            self.engine._commit(run, self.tools.work, "DE-1")
        run = self.engine.accept(run)
        self.assertEqual((run.status, self.tools.commits), ("parked", []))
        self.assertIn("Putting the change's files back", run.reason)
        self.tools.lay_fails = False
        run = self.engine.retry(run)
        self.assertEqual((run.status, run.proof_laid, self.tools.laid[-1]), ("running", False, "head-tree"))

    def test_dropping_a_run_puts_the_files_back(self):
        self.engine.drop(self.unrestored())
        self.assertEqual(self.tools.laid[-1], "head-tree")

    def test_a_restart_puts_the_files_back(self):
        self.unrestored()
        self.assertFalse(self.restart().proof_laid)
        self.assertEqual(self.tools.laid, ["base-tree", "head-tree"])

    def test_a_fix_whose_pr_ended_puts_the_files_back(self):
        run = self.unrestored()
        run.fixing, run.pr = True, "https://example.test/pr/1"
        self.engine.save(run)
        self.engine._end_fixes(run.pr, "merged")
        self.assertEqual(self.tools.laid[-1], "head-tree")

    def test_a_stacked_branch_isnt_moved_while_a_test_runs(self):
        run = self.ran(self.to_proof(), "base", 1)
        run.below = "DE-0"
        self.engine.store.exists = lambda repo, key: self.fail("it went on to move the branch")
        self.assertEqual(run.phase, "proof-head")
        self.engine.restack(run)

    def test_a_worktree_that_went_stops_the_test_and_needs_no_restore(self):
        def fails(*args, **kwargs):
            raise OSError("disk full")

        run = self.to_proof()
        shutil.rmtree(run.worktree)
        self.tools.worktree = fails
        run = self.engine.advance(run)
        self.assertEqual((run.status, run.worktree, run.proof_laid, self.tools.stopped), ("parked", "", False, [4242]))
        self.engine.drop(run)
        self.assertEqual(self.tools.laid, ["base-tree"])

    def test_an_empty_worktree_is_never_restored_into(self):
        for stop in ("drop", "restart"):
            with self.subTest(stop=stop):
                self.setUp()
                run = self.unrestored()
                run.worktree = ""
                self.engine.save(run)
                if stop == "drop":
                    self.engine.drop(run)
                else:
                    self.restart()
                self.assertEqual(self.tools.laid, ["base-tree"])


if __name__ == "__main__":
    unittest.main()
