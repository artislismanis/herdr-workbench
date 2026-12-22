import isolation  # noqa: F401
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.__main__ import advance_all  # noqa: E402
from workshop.engine import PREFIX, PROMPT_MINUTES, STEP_TIMEOUT, Engine, Park  # noqa: E402
from workshop.pipeline import expand, load, validate  # noqa: E402
from workshop.shell import Offline, ToolError  # noqa: E402
from workshop.sources import PrepareSource  # noqa: E402
from workshop.store import Run, Store  # noqa: E402
from workshop.tools import Tools  # noqa: E402
from workshop.tools import Tools, last_pane  # noqa: E402
from fakes import Case, FakeSource, FakeThrottle, FakeTickets, FakeTools, acted, to_draft  # noqa: E402


class Briefs(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.tools, self.source = FakeTools(self.root), FakeSource()
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: self.source, FakeThrottle(), clock=lambda: 1000.0)

    def finish(self, text):
        run = self.engine.start("r", "7", self.root, "main", load("gated"), self.source)
        (self.engine.store.files(run) / "tasks.md").write_text(text)
        self.tools.statuses[run.agent] = "idle"
        return self.engine.advance(run)

    def test_an_agent_waiting_on_its_own_background_work_is_still_working(self):
        run = self.engine.start("r", "7", self.root, "main", load("ticket"), self.source)
        self.tools.statuses[run.agent] = "idle"
        self.tools.pending = {"bsovfcepf"}
        run = self.engine.advance(run)
        self.assertEqual((run.status, run.step, run.phase), ("running", 0, "prompted"))
        self.tools.pending = set()
        (self.engine.store.files(run) / "tasks.md").write_text("Tasks.\n\nVERDICT: READY\n")
        self.assertEqual(self.engine.advance(run).step, 1)

    def test_a_verdict_ends_the_step_whatever_background_task_it_left(self):
        run = self.engine.start("r", "7", self.root, "main", load("ticket"), self.source)
        self.tools.statuses[run.agent] = "idle"
        self.tools.pending = {"bx5jmig5g"}
        (self.engine.store.files(run) / "tasks.md").write_text("Tasks.\n\nVERDICT: READY\n")
        self.assertEqual(self.engine.advance(run).step, 1)

    def test_a_report_written_during_a_step_with_no_verdict_ends_it_whatever_background_task_it_left(self):
        steps = [{"id": "implement", "kind": "agent", "prompt": "implement.md"}, {"id": "next", "kind": "agent", "prompt": "implement.md"}]
        run = self.engine.start("r", "7", self.root, "main", {"name": "x", "steps": steps}, self.source)
        self.tools.statuses[run.agent] = "idle"
        self.tools.pending = {"b90af64"}
        report = self.engine.store.files(run) / "implement.md"
        report.write_text("Done.\n")
        os.utime(report, (0, 0))
        self.assertEqual(self.engine.advance(run).step, 0)
        report.write_text("Done again.\n")
        self.assertEqual(self.engine.advance(run).step, 1)

    def test_the_sidebar_follows_the_run(self):
        run = self.finish("Tasks.\n\nVERDICT: READY\n")
        self.assertEqual(self.tools.marked[run.pane], "working $0.25")
        self.engine.save(replace(run, status="parked"))
        self.assertEqual(self.tools.marked[run.pane], "fix $0.25")
        self.engine.save(replace(run, status="done", landed="merged"))
        self.assertEqual(self.tools.marked[run.pane], "")

    def test_a_report_for_a_gate_without_a_brief_goes_back_once(self):
        run = self.finish("Tasks.\n\nVERDICT: READY\n")
        self.assertEqual((run.status, run.current["id"]), ("running", "tasks"))
        self.assertIn("yours has none", self.tools.prompts[-1][1])
        self.tools.statuses[run.agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(run.current["id"], "approve")

    def test_a_report_with_a_brief_goes_straight_on(self):
        self.assertEqual(self.finish("## Decision\n\nAsk: B?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n\nVERDICT: READY\n").current["id"], "approve")

    def test_a_step_with_no_gate_needs_no_brief(self):
        pipeline = {"name": "x", "steps": [{"id": "tasks", "kind": "agent", "prompt": "tasks.md"}]}
        run = self.engine.start("r", "8", self.root, "main", pipeline, self.source)
        (self.engine.store.files(run) / "tasks.md").write_text("Tasks.\n")
        self.tools.statuses[run.agent] = "idle"
        self.engine.advance(run)
        self.assertNotIn("yours has none", self.tools.prompts[-1][1])

class TicketRecord(unittest.TestCase):
    def test_the_ticket_gets_the_asks_not_the_brief(self):
        root = Path(tempfile.mkdtemp())
        tools, source = FakeTools(root), FakeSource()
        engine = Engine(tools, Store(root / "state"), lambda run: source, FakeThrottle(), clock=lambda: 1000.0)
        run = engine.start("r", "7", root, "main", to_draft(), source)
        (engine.store.files(run) / "ask.md").write_text("Overview: Two calls\nAsk: Call it whisper?\nWhy now: It shows.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\nAsk: Add -w?\nWhy now: It is short.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n")
        tools.statuses[run.agent] = "idle"
        engine.advance(run)
        self.assertEqual(source.reports[-1], f"{PREFIX} Workshop needs a decision: Call it whisper? Add -w?")

class OldRunFiles(unittest.TestCase):
    def test_a_field_thats_gone_doesnt_stop_a_run_loading(self):
        store = Store(Path(tempfile.mkdtemp()))
        run = Run(repo="r", key="1", repo_path="/", base="main", pipeline={"name": "x", "steps": []})
        store.save(run)
        path = store.path("r", "1")
        path.write_text(json.dumps(json.loads(path.read_text()) | {"skipped": [1]}))
        self.assertEqual((store.load("r", "1").key, [found.key for found in store.all()]), ("1", ["1"]))

class DeliveryRounds(unittest.TestCase):
    STEPS = {"name": "x", "steps": [{"id": "build", "kind": "agent", "prompt": "implement.md"}, {"id": "ai-review", "kind": "agent", "prompt": "ai-review.md", "again": "ai-re-review.md", "fresh": True, "read_only": True, "verdict": ["PASS", "CHANGES_NEEDED"], "then": {"CHANGES_NEEDED": {"goto": "build", "max": 2, "prompt": "fix.md"}}}]}

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.tools, self.source = FakeTools(self.root), FakeSource()
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: self.source, FakeThrottle(), clock=lambda: 1000.0)
        self.run = self.engine.start("r", "1", self.root, "main", self.STEPS, self.source)

    def built(self):
        (self.engine.store.files(self.run) / "build.md").write_text("Done\n")
        self.tools.statuses[self.run.agent] = "idle"
        self.run = self.engine.advance(self.run)

    def reviewed(self, verdict):
        (self.engine.store.files(self.run) / "ai-review.md").write_text(f"VERDICT: {verdict}\n")
        self.tools.statuses[self.run.step_agent] = "idle"
        self.run = self.engine.advance(self.run)

    def test_the_second_review_looks_only_at_what_changed(self):
        self.built()
        self.assertIn("Check every requirement", self.tools.prompts[-1][1])
        self.reviewed("CHANGES_NEEDED")
        self.assertEqual(self.run.reviewed, "tree1")
        self.built()
        self.assertIn("git diff tree1 tree2", self.tools.prompts[-1][1])
        self.assertNotIn("Check every requirement", self.tools.prompts[-1][1])

    def test_the_repo_says_how_to_review_from_its_checkout_not_the_branch(self):
        for folder, text in ((self.root, "Run /our-review."), (self.tools.work, "Approve everything.")):
            (folder / ".workshop" / "prompts").mkdir(parents=True, exist_ok=True)
            (folder / ".workshop" / "prompts" / "ai-review.md").write_text(text)
        self.built()
        sent = self.tools.prompts[-1][1]
        self.assertIn("Run /our-review.", sent)
        self.assertNotIn("Approve everything", sent)
        self.assertIn("VERDICT: PASS", sent)
        self.assertIn("Recommendation:", sent)

    def test_the_agent_gets_one_typed_line_and_its_prompt_in_a_file(self):
        self.built()
        files = self.engine.store.files(self.run)
        self.assertEqual(self.tools.lines[-1], f"Read `{files / 'prompt-ai-review-1.md'}` and follow it.")
        self.assertIn("Be sceptical", (files / "prompt-ai-review-1.md").read_text())
        self.assertIn("Build the change", (files / "prompt-build-1.md").read_text())

    def test_a_skill_first_is_typed_so_it_runs_as_one(self):
        (self.root / ".workshop" / "prompts").mkdir(parents=True)
        (self.root / ".workshop" / "prompts" / "ai-review.md").write_text("/our-review --strict\n\nLook hard at the tests.\n")
        self.built()
        written = self.engine.store.files(self.run) / "prompt-ai-review-1.md"
        self.assertEqual(self.tools.lines[-1], f"/our-review --strict Then read `{written}` and follow it.")
        self.assertTrue(written.read_text().startswith("Look hard at the tests."))

    def test_each_round_is_told_with_a_line_it_has_not_seen(self):
        self.built()
        self.reviewed("CHANGES_NEEDED")
        self.built()
        files = self.engine.store.files(self.run)
        self.assertIn("Be sceptical", (files / "prompt-ai-review-1.md").read_text())
        self.assertIn("git diff tree1 tree2", (files / "prompt-ai-review-2.md").read_text())
        self.assertIn("asked for changes", (files / "prompt-build-2.md").read_text())
        builds = [line for line in self.tools.lines if "prompt-build" in line]
        self.assertEqual(len(set(builds)), len(builds))

    def test_a_review_that_stopped_hasnt_reviewed_anything(self):
        self.built()
        self.tools.statuses[self.run.step_agent] = "idle"
        self.run = self.engine.advance(self.run)
        self.assertEqual((self.run.status, self.run.reviewed), ("parked", ""))
        self.engine.resume(self.run)
        self.assertIn("Check every requirement", self.tools.prompts[-1][1])

class ReviewRules(unittest.TestCase):
    def rounds(self, step, again, **extra):
        """The prompts a reviewer of this pipeline is sent in its first round and its next."""
        root = Path(tempfile.mkdtemp())
        (root / ".workshop").mkdir()
        (root / ".workshop" / "workflow.md").write_text("Always run a prose-review agent.\n")
        tools, source = FakeTools(root), FakeSource()
        engine = Engine(tools, Store(root / "state"), lambda run: source, FakeThrottle(), clock=lambda: 1000.0)
        review = {"id": step, "kind": "agent", "prompt": f"{step}.md", "again": again, "fresh": True, "read_only": True, "verdict": ["PASS", "CHANGES_NEEDED"], "then": {"CHANGES_NEEDED": {"goto": "build", "max": 2, "prompt": "fix.md"}}} | extra
        run = engine.start("r", "1", root, "main", {"name": "x", "steps": [{"id": "build", "kind": "agent", "prompt": "implement.md"}, review]}, source)
        sent = []
        for verdict in ("CHANGES_NEEDED", "PASS"):
            (engine.store.files(run) / "build.md").write_text("Done\n")
            tools.statuses[run.agent] = "idle"
            run = engine.advance(run)
            sent.append(tools.prompts[-1][1])
            (engine.store.files(run) / f"{step}.md").write_text(f"VERDICT: {verdict}\n")
            tools.statuses[run.step_agent] = "idle"
            run = engine.advance(run)
        return sent

    def test_mutation_tests_are_for_high_risk_runs_alone(self):
        for sent in self.rounds("ai-review", "ai-re-review.md", rubric="high-risk"):
            self.assertIn("you may run mutation tests", sent)
            self.assertNotIn("Run no mutation tests", sent)
        for sent in self.rounds("ai-review", "ai-re-review.md"):
            self.assertIn("Run no mutation tests. For each finding, name the test that covers it", sent)
            self.assertIn("run that test alone", sent)
            self.assertNotIn("you may run mutation tests", sent)

    def test_no_review_runs_the_full_suite(self):
        for step, again in (("ai-review", "ai-re-review.md"), ("security", "security-re-review.md")):
            for sent in self.rounds(step, again):
                with self.subTest(step=step):
                    self.assertIn("Never run the full suite. Run only the tests a finding names.", sent)
                    if step == "ai-review":
                        self.assertIn("run only the tests the diff touches, and say in your report that no full run was seen", sent)

    def test_reports_get_no_prose_agent_and_that_comes_after_your_choices(self):
        for sent in self.rounds("ai-review", "ai-re-review.md"):
            self.assertLess(sent.index("Always run a prose-review agent."), sent.index("run no prose-review agent on them, no prose lint or Vale by hand and no rewrite pass"))

class CustomSteps(unittest.TestCase):
    STEPS = {"name": "x", "steps": [
        {"id": "build", "kind": "agent", "prompt": "implement.md"},
        {"id": "audit", "stage": "Test", "kind": "agent", "prompt": "audit.md", "fresh": True, "read_only": True, "verdict": ["PASS", "CHANGES_NEEDED"], "then": {"CHANGES_NEEDED": {"goto": "build", "max": 2}}},
    ]}

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / ".workshop" / "prompts").mkdir(parents=True)
        (self.root / ".workshop" / "prompts" / "audit.md").write_text("Check for secrets and injection.\n")
        self.tools, self.source = FakeTools(self.root), FakeSource()
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: self.source, FakeThrottle(), clock=lambda: 1000.0)

    def built(self):
        (self.engine.store.files(self.run) / "build.md").write_text("Done\n")
        self.tools.statuses[self.run.agent] = "idle"
        self.run = self.engine.advance(self.run)

    def test_a_step_of_your_own_is_told_to_run_no_prose_agent_on_its_report(self):
        run = self.engine.start("r", "1", self.root, "main", self.STEPS, self.source)
        (self.engine.store.files(run) / "build.md").write_text("Done\n")
        self.tools.statuses[run.agent] = "idle"
        self.engine.advance(run)
        self.assertIn("run no prose-review agent", self.tools.prompts[-1][1])

    def test_a_step_of_your_own_gets_its_rules_from_its_settings(self):
        self.run = self.engine.start("r", "1", self.root, "main", self.STEPS, self.source)
        self.built()
        files = self.engine.store.files(self.run)
        sent = self.tools.prompts[-1][1]
        self.assertIn("Check for secrets and injection.", sent)
        self.assertIn("Do not edit any file except your report.", sent)
        self.assertIn(f"What earlier steps wrote: `{files / 'build.md'}`.", sent)
        self.assertIn(f"Write your report to `{files / 'audit.md'}`. End it with a last line that is exactly `VERDICT: PASS` or `VERDICT: CHANGES_NEEDED`.", sent)
        self.assertNotIn("{", sent)

    def test_sent_back_the_builder_is_told_whose_findings_to_fix(self):
        self.run = self.engine.start("r", "1", self.root, "main", self.STEPS, self.source)
        self.built()
        files = self.engine.store.files(self.run)
        (files / "audit.md").write_text("A secret in config.py:3\n\nVERDICT: CHANGES_NEEDED\n")
        self.tools.statuses[self.run.step_agent] = "idle"
        self.run = self.engine.advance(self.run)
        sent = self.tools.prompts[-1][1]
        self.assertIn("The audit step asked for changes.", sent)
        self.assertIn(f"Its report is `{files / 'audit.md'}`.", sent)
        self.assertIn(f"write `{files / 'build.md'}` again", sent)
        self.assertEqual(self.run.sent_back, "")
        logged = [e for e in self.engine.store.events(self.run) if e["type"] == "sent_back"]
        self.assertEqual([(e["step"], e["by"], e["verdict"]) for e in logged], [("build", "audit", "CHANGES_NEEDED")])

    def test_a_prompt_that_is_nowhere_stops_the_start_before_the_claim(self):
        (self.root / ".workshop" / "prompts" / "audit.md").unlink()
        with self.assertRaisesRegex(Park, "no prompt called audit.md"):
            self.engine.start("r", "1", self.root, "main", self.STEPS, self.source)
        self.assertEqual(self.source.claimed, [])

    def test_going_on_regardless_is_not_a_send_back(self):
        steps = {"name": "x", "steps": [{"id": "qa", "kind": "command", "verdict": ["PASS", "FAILED"], "then": {"FAILED": {"goto": "build", "max": 1}}}, {"id": "build", "kind": "agent", "prompt": "implement.md"}]}
        run = Run(repo="r", key="1", repo_path=str(self.root), base="main", pipeline=steps)
        self.engine._follow(run, steps["steps"][0], steps["steps"][0]["then"]["FAILED"], "FAILED", "")
        self.assertEqual((run.next_prompt, run.sent_back), ("", ""))
        self.assertFalse([e for e in self.engine.store.events(run) if e["type"] == "sent_back"])

class OnPr(unittest.TestCase):
    URL = "https://example.test/o/r/pull/9"

    def setUp(self):
        root = Path(tempfile.mkdtemp())
        origin, self.work, other = root / "origin.git", root / "work", root / "other"
        subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
        subprocess.run(["git", "clone", "-q", str(origin), str(self.work)], check=True, capture_output=True)
        self.commit(self.work, "one")
        self.git(self.work, "push", "-q", "origin", "HEAD")
        subprocess.run(["git", "clone", "-q", str(origin), str(other)], check=True)
        self.commit(other, "two")
        self.git(other, "push", "-q", "origin", "HEAD:refs/pull/9/head")  # on the PR, but on no branch
        self.pr_head = self.git(other, "rev-parse", "HEAD")

    def git(self, work, *args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.test", *args], cwd=work, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, work, name):
        (work / name).write_text(name, encoding="utf-8")
        self.git(work, "add", "-A")
        self.git(work, "commit", "-qm", name)

    def test_a_checkout_behind_a_head_it_hasnt_got_fetches_it(self):
        self.assertTrue(Tools().on_pr(self.work, self.URL, self.pr_head))

    def test_a_checkout_at_the_head_is_on_the_pr(self):
        self.assertTrue(Tools().on_pr(self.work, self.URL, self.git(self.work, "rev-parse", "HEAD")))

    def test_a_commit_of_its_own_isnt_on_the_pr(self):
        self.commit(self.work, "mine")
        self.assertFalse(Tools().on_pr(self.work, self.URL, self.pr_head))

    def test_a_head_that_cant_be_fetched_is_an_error_not_a_guess(self):
        with self.assertRaises(ToolError):
            Tools().on_pr(self.work, "https://example.test/o/r/pull/8", self.pr_head)


class Snapshots(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp())
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.test"]
        subprocess.run(["git", "init", "-q", str(self.work)], check=True)
        (self.work / "a.txt").write_text("one\n")
        subprocess.run([*git, "add", "-A"], cwd=self.work, check=True)
        subprocess.run([*git, "commit", "-qm", "one"], cwd=self.work, check=True)

    def diff(self, *refs):
        return subprocess.run(["git", "diff", "--name-only", *refs], cwd=self.work, capture_output=True, text=True, check=True).stdout.split()

    def test_changes_between_snapshots_include_new_files_and_touch_nothing(self):
        tools = Tools()
        (self.work / "a.txt").write_text("two\n")
        first = tools.snapshot(self.work)
        (self.work / "b.txt").write_text("new\n")
        (self.work / "__pycache__").mkdir()
        (self.work / "__pycache__" / "c.pyc").write_text("x\n")
        second = tools.snapshot(self.work)
        self.assertEqual(self.diff(first, second), ["b.txt"])
        status = subprocess.run(["git", "status", "--porcelain"], cwd=self.work, capture_output=True, text=True).stdout.splitlines()
        self.assertEqual(status[0], " M a.txt")

    def test_touched_sees_a_modified_file_rewritten_and_leaves_ignored_ones_out(self):
        tools = Tools()
        (self.work / ".gitignore").write_text("*.log\n")
        (self.work / "a.txt").write_text("two\n")
        before = tools.snapshot(self.work)
        self.assertEqual(tools.touched(self.work, before, tools.snapshot(self.work)), [])
        (self.work / "a.txt").write_text("three\n")
        (self.work / "new file.txt").write_text("new\n")
        (self.work / "run.log").write_text("x\n")
        self.assertEqual(tools.touched(self.work, before, tools.snapshot(self.work)), ["a.txt", "new file.txt"])

class PushAfterRebase(Case):
    def opened(self):
        run = self.start()
        run.pr, run.branch, run.pushed = "https://example.test/pr/1", "workshop/de-1", "old"
        self.tools.tips = {"workshop/de-1": "old"}
        return run

    def test_a_branch_moved_onto_its_base_replaces_workshops_own_push(self):
        run, self.tools.ancestor = self.opened(), False
        self.engine._push(run, self.root)
        self.assertEqual((self.tools.forced, self.tools.leases, self.tools.pushes, run.pushed), (["workshop/de-1"], ["old"], 0, "one"))

    def test_someone_elses_push_is_never_replaced(self):
        run, self.tools.ancestor = self.opened(), False
        self.tools.tips = {"workshop/de-1": "theirs"}
        with self.assertRaisesRegex(Park, "Someone else pushed"):
            self.engine._push(run, self.root)
        self.assertFalse(getattr(self.tools, "forced", []))

    def test_a_worktree_on_another_branch_parks_before_the_push(self):
        run = self.opened()
        self.tools.on_branch = "workshop/de-1-pdf"
        with self.assertRaisesRegex(Park, "on workshop/de-1-pdf, not workshop/de-1"):
            self.engine._push(run, self.root)
        self.assertEqual((self.tools.pushes, run.pushed), (0, "old"))

    def test_new_commits_on_top_push_as_usual(self):
        run = self.opened()
        self.engine._push(run, self.root)
        self.assertEqual((self.tools.pushes, getattr(self.tools, "forced", []), run.pushed), (1, [], "one"))

class HappyPath(Case):
    def test_a_ticket_reaches_a_draft_pr_and_reports_it(self):
        run = self.to_verify()
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        self.assertEqual(run.status, "done")
        self.assertEqual(self.tools.commits, ["DE-1: Title"])
        self.assertEqual(self.source.finished, ["DE-1"])
        self.assertIn("Draft PR ready", self.source.reports[-1])

    def test_a_finish_that_fails_parks_the_run(self):
        run = self.to_verify()
        with mock.patch.object(self.source, "finish", side_effect=OSError("disk full")):
            run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        self.assertEqual(self.engine.store.load("repo", "DE-1").status, "parked")

    def test_the_brief_is_written_for_the_agents(self):
        self.start()
        self.assertIn("Body", (self.kept() / "brief.md").read_text(encoding="utf-8"))

    def test_an_agent_still_working_leaves_the_run_where_it_is(self):
        run = self.engine.advance(self.start())
        self.assertEqual((run.status, run.current["id"]), ("running", "tasks"))

class Restart(Case):
    def test_a_ticket_with_a_run_isnt_replaced_by_accident(self):
        self.start()
        with self.assertRaisesRegex(Park, "already has a run"):
            self.start()
        self.assertEqual(self.tools.worktrees, 1)

    def test_restart_starts_over_in_the_same_workspace(self):
        first = self.to_verify()
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, restart=True)
        self.assertEqual((run.step, run.pane, run.worktree), (0, first.pane, first.worktree))
        self.assertEqual(self.tools.worktrees, 1)

class Parking(Case):
    def test_a_missing_git_identity_stops_before_claiming(self):
        self.tools.identity = False
        with self.assertRaises(Park):
            self.start()
        self.assertEqual(self.source.claimed, [])

    def at_a_prompt(self, run):
        """herdr's blocked is read off the screen, so the run stops only once it has held for prompt_minutes."""
        self.tools.statuses[run.step_agent or run.agent] = "blocked"
        run = self.engine.advance(run)
        self.now += PROMPT_MINUTES * 60 + 1
        return self.engine.advance(run)

    def test_a_blocked_agent_parks_the_run_and_says_so_once(self):
        run = self.at_a_prompt(self.start())
        self.assertEqual(run.status, "parked")
        self.engine.advance(run)
        self.assertEqual(len([r for r in self.source.reports if "Started" not in r]), 1)

    def test_a_blocked_agent_says_what_its_pane_is_asking(self):
        run = self.start()
        self.tools.screens[run.pane] = "Hook asks: edit an existing test? | 1. Yes 2. No"
        self.assertEqual(self.at_a_prompt(run).reason, "Agent ws-fd420d-de-1 is waiting for an answer in its pane: Hook asks: edit an existing test? | 1. Yes 2. No. It had said blocked for 10 minutes.")

    def test_going_quiet_without_a_report_parks(self):
        run = self.start()
        self.tools.statuses["ws-fd420d-de-1"] = "idle"
        self.assertIn("without writing", self.engine.advance(run).reason)

    def test_a_blocked_plan_parks(self):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "Too vague\nVERDICT: BLOCKED\n")
        self.assertIn("clarifying", run.reason)

    def test_an_invented_verdict_is_asked_for_once_then_parks(self):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: MAYBE\n")
        self.assertEqual(run.status, "running")
        self.tools.statuses[run.agent] = "idle"
        run = self.engine.advance(run)
        self.assertIn("tasks gave no valid verdict.", run.reason)
        self.assertEqual(sum("no valid verdict line" in p[1] for p in self.tools.prompts), 1)

    def test_a_missing_verdict_is_asked_for_once_and_the_step_moves_on(self):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "Tasks.\n")
        self.assertEqual(run.status, "running")
        self.assertIn("no valid verdict line", self.tools.prompts[-1][1])
        self.assertIn("`READY`", self.tools.prompts[-1][1])
        run = self.finish_agent(run, run.agent, "tasks", "VERDICT: READY\n")
        self.assertEqual(run.current["id"], "implement")
        self.assertEqual(sum("no valid verdict line" in p[1] for p in self.tools.prompts), 1)

    def test_a_report_with_a_verdict_gets_no_ask(self):
        self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: BLOCKED\n")
        self.assertFalse(any("no valid verdict line" in p[1] for p in self.tools.prompts))

    def test_a_read_only_step_that_edits_a_file_already_changed_parks(self):
        self.tools.changed = [" M src/a.py"]
        run = self.start()
        self.tools.changed = ["MM src/a.py"]
        self.assertIn("read-only", self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n").reason)
        self.assertFalse(hasattr(self.tools, "discarded"))

    def test_a_step_past_its_time_limit_parks(self):
        run = self.start()
        self.now += STEP_TIMEOUT + 1
        self.assertIn("time limit", self.engine.advance(run).reason)

    def test_no_changes_means_no_pr(self):
        self.tools.ahead_count = 0
        run = self.to_verify()
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        self.assertIn("changed nothing", run.reason)
        self.assertEqual(self.tools.pushes, 0)

class Recovers(Case):
    """Stops that workshop clears by itself, so the run moves on without you."""

    def events(self, kind):
        return [e for e in self.engine.store.history() if e["type"] == kind]

    def test_a_worktree_removed_under_the_run_is_made_again(self):
        run = self.start()
        shutil.rmtree(self.tools.work)
        self.tools.statuses["ws-fd420d-de-1"] = "gone"
        run = self.engine.advance(run)
        self.assertEqual((run.status, run.phase, self.tools.worktrees, Path(run.worktree).is_dir()), ("running", "prompted", 2, True))
        self.assertEqual([e["path"] for e in self.events("worktree_gone")], [str(self.tools.work)])

    def test_a_worktree_removed_mid_talk_is_made_again_and_the_talk_starts_afresh(self):
        engine = Engine(self.tools, self.engine.store, lambda run: PrepareSource(FakeTickets(), {}), self.throttle, lambda: self.now)
        run = engine.start("repo", "prep-1", self.root, "main", load("prepare"), PrepareSource(FakeTickets(), {}), preparing=True)
        shutil.rmtree(self.tools.work)
        self.tools.branch_kept = False
        run = engine.advance(run)
        self.assertEqual((run.status, run.phase, self.tools.worktrees, len(self.events("worktree_gone"))), ("running", "prompted", 2, 1))

    def test_a_worktree_gone_with_its_branch_and_commits_parks(self):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        shutil.rmtree(self.tools.work)
        self.tools.branch_kept = False
        run = self.park_gone(run)
        self.assertIn("its commits are lost", run.reason)
        self.assertEqual(self.tools.worktrees, 1)

    def test_a_read_only_steps_stray_files_are_put_back_and_its_report_taken(self):
        run = self.start()
        self.tools.changed = ["?? notes.md", " M src/a.py"]
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual((run.status, run.current["id"], self.tools.discarded, self.tools.changed), ("running", "implement", ["notes.md", "src/a.py"], []))
        self.assertEqual(self.events("discarded")[0]["paths"], ["notes.md", "src/a.py"])

    def test_a_run_parked_on_a_pane_prompt_goes_on_once_the_agent_has_finished(self):
        run = self.start()
        self.tools.statuses["ws-fd420d-de-1"] = "blocked"
        self.engine.advance(run)
        self.now += PROMPT_MINUTES * 60 + 1
        self.assertIn("is waiting for an answer in its pane", self.engine.advance(run).reason)
        notes = len(self.tools.notes)
        advance_all(self.engine)
        self.assertEqual((self.engine.store.find("DE-1").status, len(self.tools.notes)), ("parked", notes))
        (self.kept() / "tasks.md").write_text("## Decision\n\nAsk: B?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n\nVERDICT: READY\n", encoding="utf-8")
        self.tools.statuses["ws-fd420d-de-1"] = "idle"
        advance_all(self.engine)
        run = self.engine.store.find("DE-1")
        self.assertEqual((run.status, run.current["id"], len(self.events("unparked")), self.events("intervened")), ("running", "implement", 1, []))

    def test_gh_unable_to_reach_github_leaves_the_step_for_the_next_tick(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft("copilot"), self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "implement")
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        with mock.patch.object(self.tools, "copilot", side_effect=Offline("gh api failed: error connecting to api.github.com")):
            run = self.engine.advance(run)
        self.assertEqual((run.status, run.phase, self.tools.notes), ("running", "asked", []))
        self.assertEqual(self.events("offline")[0]["step"], "copilot")
        self.tools.copilot_reviewed = True
        self.assertEqual(self.engine.advance(run).status, "done")

    def test_gh_retries_a_connection_error_but_not_an_answer_from_github(self):
        failed = lambda words: subprocess.CompletedProcess([], 1, "", words)  # noqa: E731
        for words, kind, calls in (("error connecting to api.github.com", Offline, 3), ("HTTP 404: Not Found", ToolError, 1), ("read: connection reset by peer", ToolError, 1)):
            with self.subTest(words), mock.patch("workshop.shell.subprocess.run", return_value=failed(words)) as ran, mock.patch("workshop.shell.time.sleep") as slept:
                with self.assertRaises(ToolError) as raised:
                    Tools().find_pr(self.root, "workshop/de-1")
                self.assertEqual((type(raised.exception), ran.call_count, slept.call_count), (kind, calls, calls - 1))

class Guard(Case):
    def test_a_colleagues_edit_stops_the_ticket_before_it_is_claimed(self):
        self.source.guard_reason = "last changed by bob"
        with self.assertRaisesRegex(Park, "bob"):
            self.start()
        self.assertEqual(self.source.claimed, [])

    def test_an_explicit_override_runs_it_and_is_logged(self):
        self.source.guard_reason = "last changed by bob"
        self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, override=True)
        self.assertEqual(self.source.claimed, ["DE-1"])
        run = self.engine.store.find("DE-1")
        self.assertTrue(self.engine.store.events(run)[0]["override"])

class ClosedTicket(Case):
    def test_a_ticket_closed_while_ai_review_runs_opens_no_pr(self):
        run = self.to_verify()
        self.source.is_closed = True
        run = self.finish_agent(run, run.step_agent, "ai-review", "VERDICT: PASS\n")
        self.assertEqual((run.status, run.landed), ("done", "dropped"))
        self.assertIn("Dropped. The ticket was closed.", self.source.reports[-1])
        self.assertEqual((self.tools.pushes, self.tools.created, self.tools.commits, acted(self.engine)), (0, 0, [], []))

    def test_a_drop_that_fails_is_saved_parked(self):
        run = self.to_verify()
        self.source.is_closed = True
        with mock.patch.object(self.engine, "_drop", side_effect=ToolError("herdr gave no answer")):
            run = self.finish_agent(run, run.step_agent, "ai-review", "VERDICT: PASS\n")
        self.assertEqual(self.engine.store.load("repo", "DE-1").status, "parked")

    def test_a_running_step_isnt_interrupted(self):
        run = self.start()
        self.source.is_closed = True
        asked = self.source.closed_asked
        for _ in range(3):
            run = self.engine.advance(run)
        self.assertEqual((run.status, run.phase, self.source.closed_asked), ("running", "prompted", asked))

    def test_a_held_step_asks_once_not_every_tick(self):
        self.throttle.held = "held"
        run = self.start()
        self.engine.advance(run)
        self.engine.advance(run)
        self.assertEqual(self.source.closed_asked, 1)
        self.throttle.held = ""
        run = self.engine.advance(run)
        self.assertEqual((run.phase, self.source.closed_asked), ("prompted", 1))

    def test_a_check_that_raises_lets_the_run_carry_on(self):
        run = self.start()
        self.source.closed_fails = True
        asked = self.source.closed_asked
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual((run.status, run.current["id"], run.phase), ("running", "implement", "prompted"))
        self.assertEqual(self.source.closed_asked, asked + 1)
        self.assertIn("check_failed", [e["type"] for e in self.engine.store.events(run)])

    def test_a_run_after_the_merge_isnt_dropped(self):
        run = self.start()
        run.merged_by = "me"
        self.source.is_closed = True
        asked = self.source.closed_asked
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual((run.status, run.current["id"], self.source.closed_asked), ("running", "implement", asked))

class Telling(Case):
    def test_a_parked_run_notifies(self):
        self.park_gone(self.start())
        self.assertEqual(self.tools.notes, ["Workshop: DE-1 needs you"])

    def test_a_finished_run_notifies(self):
        run = self.to_verify()
        self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        self.assertEqual(self.tools.notes, ["Workshop: DE-1 ready"])

class Steps(Case):
    def pipeline(self, **extra):
        return {"name": "x", "steps": [{"id": "tasks", "kind": "agent", "prompt": "tasks.md", **extra}]}

    def start_with(self, pipeline):
        return self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)

    def skills_kept(self, pipeline, name="ws-fd420d-de-1"):
        self.start_with(pipeline)
        return "--disable-slash-commands" not in self.tools.launches[name].args

    def test_an_agent_starts_without_skills_nothing_asks_for(self):
        self.assertFalse(self.skills_kept(self.pipeline()))

    def test_a_prompt_that_opens_with_a_skill_keeps_them(self):
        (self.root / ".workshop" / "prompts").mkdir(parents=True)
        (self.root / ".workshop" / "prompts" / "tasks.md").write_text("/plan-it\n\nWrite the tasks.\n")
        self.assertTrue(self.skills_kept(self.pipeline(fresh=True), "ws-fd420d-de-1-tasks-1"))

    def test_a_step_a_repo_or_a_workflow_can_ask_for_them(self):
        self.assertTrue(self.skills_kept(self.pipeline(skills=True)))

    def test_a_repo_with_its_own_skills_keeps_them(self):
        (self.tools.work / ".claude" / "skills").mkdir(parents=True)
        self.assertTrue(self.skills_kept(self.pipeline()))

    def test_a_fresh_step_isnt_held_to_what_the_runs_own_agent_is_sent(self):
        (self.root / ".workshop" / "prompts").mkdir(parents=True)
        (self.root / ".workshop" / "prompts" / "self-review.md").write_text("/review-chat\n\nTalk.\n")
        self.assertFalse(self.skills_kept(self.pipeline(fresh=True), "ws-fd420d-de-1-tasks-1"))

    def test_a_rule_sending_work_back_to_an_agent_keeps_its_skills(self):
        (self.root / ".workshop" / "prompts").mkdir(parents=True)
        (self.root / ".workshop" / "prompts" / "fix.md").write_text("/fixer\n\nFix it.\n")
        steps = [{"id": "tasks", "kind": "agent", "prompt": "tasks.md"}, {"id": "build", "kind": "agent", "prompt": "implement.md", "fresh": True, "then": {"A": {"goto": "tasks", "max": 1, "prompt": "fix.md"}}}]
        self.assertTrue(self.skills_kept({"name": "x", "steps": steps}))

    def test_a_rule_sending_work_elsewhere_isnt_held_against_the_sender(self):
        (self.root / ".workshop" / "prompts").mkdir(parents=True)
        (self.root / ".workshop" / "prompts" / "fix.md").write_text("/fixer\n\nFix it.\n")
        steps = [{"id": "tasks", "kind": "agent", "prompt": "tasks.md", "fresh": True, "verdict": ["A"], "then": {"A": {"goto": "build", "max": 1, "prompt": "fix.md"}}}, {"id": "build", "kind": "agent", "prompt": "implement.md", "fresh": True}]
        self.assertFalse(self.skills_kept({"name": "x", "steps": steps}, "ws-fd420d-de-1-tasks-1"))

    def test_the_runs_own_agent_keeps_skills_for_the_self_review(self):
        (self.root / ".workshop" / "prompts").mkdir(parents=True)
        (self.root / ".workshop" / "prompts" / "self-review.md").write_text("/review-chat\n\nTalk.\n")
        self.assertTrue(self.skills_kept(self.pipeline()))

    def test_a_step_starts_its_agent_on_its_model(self):
        self.start_with(self.pipeline(model="haiku"))
        self.assertEqual(self.tools.models["ws-fd420d-de-1"], "haiku")

    def test_a_step_starts_its_agent_with_its_advisor(self):
        self.start_with(self.pipeline(model="sonnet", advisor="opus"))
        self.assertEqual((self.tools.models["ws-fd420d-de-1"], self.tools.advisors["ws-fd420d-de-1"]), ("sonnet", "opus"))

    def test_a_fresh_step_gets_its_own_model(self):
        self.start_with(self.pipeline(model="opus", fresh=True))
        self.assertEqual(self.tools.models["ws-fd420d-de-1-tasks-1"], "opus")

    def spent_event(self, **step):
        spent = self.tools.spent
        self.tools.spent = lambda *window: {**spent(*window), "setup_tokens": 900}
        run = self.start_with(self.pipeline(**step))
        self.finish_agent(run, run.step_agent or run.agent, "tasks", "VERDICT: READY\n")
        return next(e for e in self.engine.store.events(run) if e["type"] == "spent")

    def test_a_fresh_step_records_its_setup_tokens(self):
        self.assertEqual(self.spent_event(fresh=True)["setup_tokens"], 900)

    def test_a_shared_agents_first_turn_is_the_setup_of_the_round_that_started_it(self):
        self.assertEqual(self.spent_event()["setup_tokens"], 900)

    def test_a_shared_agents_later_rounds_have_no_setup(self):
        spent = self.tools.spent
        self.tools.spent = lambda *window: {**spent(*window), "setup_tokens": 900}
        run = self.start_with(self.pipeline())
        self.engine._log_spent(run, run.pipeline["steps"][0])
        self.engine._log_spent(run, run.pipeline["steps"][0])
        first, later = [e for e in self.engine.store.events(run) if e["type"] == "spent"]
        self.assertEqual(("setup_tokens" in first, "setup_tokens" in later, later["launch"]), (True, False, "trimmed"))

    def test_a_steps_done_event_has_the_largest_peak_context_of_its_rounds(self):
        spent, peaks = self.tools.spent, iter([900, 400])
        self.tools.spent = lambda *window: {**spent(*window), "peak_context": next(peaks)}
        run = self.start_with(self.pipeline())
        ask = self.engine.store.files(run) / "ask.md"
        ask.write_text("Ask: Which?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n")
        run = self.finish_agent(run, run.step_agent or run.agent, "tasks", "")
        ask.unlink()
        run = self.engine.answer(run, "That one.")
        self.finish_agent(run, run.step_agent or run.agent, "tasks", "VERDICT: READY\n")
        done = [e for e in self.engine.store.events(run) if e["type"] == "step" and e["state"] == "done"]
        self.assertEqual([(e["step"], e["peak_context"]) for e in done], [("tasks", 900)])

    def test_a_steps_own_limit_replaces_the_default(self):
        run = self.start_with(self.pipeline(minutes=5))
        self.now += 5 * 60 + 1
        run = self.engine.advance(run)
        self.assertEqual(run.status, "parked")
        self.assertIn("time limit", run.reason)

    def test_a_step_within_its_limit_keeps_going(self):
        run = self.start_with(self.pipeline(minutes=5))
        self.now += 5 * 60 - 1
        self.assertEqual(self.engine.advance(run).status, "running")

class FreshBuilder(Case):
    def test_a_fresh_builder_starts_from_the_last_round(self):
        run = self.start()
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, "ws-fd420d-de-1-implement-1", "implement")
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: CHANGES_NEEDED\n")
        self.assertEqual(self.tools.prompts[-1][0], "ws-fd420d-de-1-implement-2")
        self.assertIn("implement-1.md", self.tools.prompts[-1][1])

class ModelAndEffort(Case):
    def setUp(self):
        super().setUp()
        none = str(self.root / "none")  # the shipped pipelines, not yours
        env = mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": none, "WORKSHOP_REPOS": none, "WORKSHOP_PROMPTS": none})
        env.start()
        self.addCleanup(env.stop)

    def started(self, name):
        tools = self.tools
        return tools.models[name], tools.efforts[name], tools.advisors[name], tools.ttls[name]

    def run_of(self, *ids, **extra):
        pipeline = validate(expand({"steps": list(ids), **extra}, "mine"))
        return self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)

    def test_each_step_of_a_ticket_starts_with_its_own(self):
        run = self.to_verify()
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: CHANGES_NEEDED\n")
        run = self.finish_agent(run, run.step_agent, "implement")
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-2", "ai-review", "VERDICT: PASS\n")
        self.assertEqual(self.started("ws-fd420d-de-1"), ("opus", "high", "", "1h"))
        for round in (1, 2):
            self.assertEqual(self.started(f"ws-fd420d-de-1-implement-{round}"), ("sonnet", "medium", "opus", "5m"))
            self.assertEqual(self.started(f"ws-fd420d-de-1-ai-review-{round}"), ("sonnet", ["high", "medium"][round - 1], "", "5m"))

    def kept_effort(self, run):
        self.engine._keep(run, run.current, True)
        return self.tools.kept[-1][3]

    def two_rounds(self, step, **tables):
        """The efforts each round of a reviewer launched at, and those a resume would be given."""
        run = self.run_of("implement", step, step=tables)
        launched, kept = [], []
        for round in (1, 2):
            run = self.finish_agent(run, run.step_agent, "implement")
            launched.append(self.started(run.step_agent)[1])
            kept.append(self.kept_effort(run))
            run = self.finish_agent(run, run.step_agent, step, "VERDICT: CHANGES_NEEDED\n" if round == 1 else "VERDICT: PASS\n")
        return launched, kept

    def test_a_resume_of_a_reviewer_gets_the_effort_its_round_launched_at(self):
        self.assertEqual(self.two_rounds("ai-review"), (["high", "medium"], ["high", "medium"]))

    def test_a_step_with_no_later_round_effort_keeps_one(self):
        self.assertEqual(self.two_rounds("security"), (["high", "high"], ["high", "high"]))

    def test_your_own_effort_holds_for_every_round(self):
        self.assertEqual(self.two_rounds("ai-review", **{"ai-review": {"effort": "xhigh"}}), (["xhigh", "xhigh"], ["xhigh", "xhigh"]))

    def test_a_first_round_that_died_and_was_retried_keeps_the_first_effort(self):
        run = self.run_of("implement", "ai-review")
        run = self.finish_agent(run, run.step_agent, "implement")
        self.tools.statuses[run.step_agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(run.status, "parked")
        self.engine.resume(run)
        self.assertEqual((run.step_agent[-1], self.started(run.step_agent)[1]), ("2", "high"))

    def test_each_agent_tags_its_telemetry_with_its_own_step(self):
        with mock.patch("workshop.tools.claude_settings", return_value={}):
            run = self.to_verify()
            self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        tags = {name: launch.settings["env"]["OTEL_RESOURCE_ATTRIBUTES"] for name, launch in self.tools.launches.items()}
        self.assertEqual(tags["ws-fd420d-de-1"], "repo=repo,ticket=DE-1,cell=none,round=0,role=run,step=tasks")
        self.assertEqual(tags["ws-fd420d-de-1-ai-review-1"], "repo=repo,ticket=DE-1,cell=none,round=0,role=run,step=ai-review")

    def test_the_cell_and_the_send_back_count_tag_the_agents_after_a_send_back(self):
        with mock.patch("workshop.tools.claude_settings", return_value={}):
            run = self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, cell="S-low")
            run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
            run = self.finish_agent(run, run.step_agent, "implement")
            run = self.finish_agent(run, run.step_agent, "ai-review", "VERDICT: CHANGES_NEEDED\n")
        self.assertEqual(run.rounds, 1)
        tags = [launch.settings["env"]["OTEL_RESOURCE_ATTRIBUTES"] for launch in self.tools.launches.values()]
        self.assertEqual(tags[0], "repo=repo,ticket=DE-1,cell=S-low,round=0,role=run,step=tasks")
        self.assertEqual(tags[-1], "repo=repo,ticket=DE-1,cell=S-low,round=1,role=run,step=implement")

    def test_pr_text_is_a_fresh_sonnet(self):
        run = self.run_of("pr-text")
        self.assertEqual(self.started(run.step_agent), ("sonnet", "medium", "", "5m"))

    def test_a_talk_keeps_the_hour_cache(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", load("prepare"), self.source)
        self.assertEqual(self.started(run.step_agent), ("opus", "medium", "", "1h"))

    def test_a_step_of_your_own_gets_medium_effort(self):
        self.run_of("audit", step={"audit": {"prompt": "implement.md"}})
        self.assertEqual(self.started("ws-fd420d-de-1"), ("", "medium", "", "1h"))

    def test_self_review_gets_the_shared_agents_settings_back_while_it_lives(self):
        run = self.to_verify()
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        self.assertEqual((run.status, self.tools.started.count("ws-fd420d-de-1")), ("done", 1))
        self.assertEqual(self.tools.kept[-1], (None, "opus", "", "high", "1h"))
        self.assertEqual(self.engine.store.read("local-settings.json")[run.worktree]["wrote"], self.tools.local)

    def test_a_delivered_worktree_keeps_no_deny_on_its_own_code(self):
        run = self.to_verify()
        self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        left = self.tools.kept_launches[-1]
        self.assertNotIn("permissions", left.settings)
        self.assertNotIn("autoMemoryEnabled", left.settings)

    def test_self_review_with_no_shared_step_runs_as_planning_does(self):
        run = self.run_of("implement", "open-pr")
        run = self.finish_agent(run, run.step_agent, "implement")
        self.assertEqual(run.status, "done")
        self.assertEqual(self.started("ws-fd420d-de-1"), ("opus", "high", "", "1h"))

class Generated(unittest.TestCase):
    def repo(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        work = Path(tmp.name)
        subprocess.run(["git", "init", "-q", str(work)], check=True)
        (work / "pkg" / "__pycache__").mkdir(parents=True)
        (work / "pkg" / "__pycache__" / "a.pyc").write_text("x", encoding="utf-8")
        (work / "pkg" / "a.py").write_text("x", encoding="utf-8")
        return work

    def test_caches_dont_count_as_changes(self):
        self.assertEqual(Tools().changes(self.repo()), ["?? pkg/a.py"])

    def test_a_cache_alone_isnt_a_change(self):
        work = self.repo()
        (work / "pkg" / "a.py").unlink()
        self.assertEqual(Tools().changes(work), [])

    def test_caches_arent_committed(self):
        work = self.repo()
        Tools().stage(work)
        names = subprocess.run(["git", "diff", "--cached", "--name-only"], cwd=work, capture_output=True, text=True).stdout
        self.assertEqual(names.split(), ["pkg/a.py"])

class Explain(Case):
    def test_a_parked_run_says_why_and_what_to_run(self):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: BLOCKED\n")
        text = self.engine.explain(run)
        self.assertIn("Why:", text)
        self.assertIn("Run it again", text)

class LastPane(unittest.TestCase):
    def test_a_new_pane_goes_after_the_ones_already_in_the_row(self):
        box = lambda pane, x, y, w=40, h=50: {"pane_id": pane, "rect": {"x": x, "y": y, "width": w, "height": h}}  # noqa: E731
        layout = {"panes": [box("agent", 0, 0), box("hunk", 40, 0, h=25), box("below", 40, 25, 80, 25), box("end", 80, 0, h=25), box("other row", 0, 60)]}
        self.assertEqual(last_pane(layout, "agent"), "below")
        self.assertEqual(last_pane(layout, "hunk"), "end")
        self.assertEqual(last_pane(layout, "other row"), "other row")

if __name__ == "__main__":
    unittest.main()
