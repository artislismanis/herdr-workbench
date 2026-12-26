import isolation  # noqa: F401
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import answers, lead, merging, profiles, rules, tick, transcripts, workstreams  # noqa: E402
from workshop.tools import Lost, Uncompared  # noqa: E402
from workshop.__main__ import check_approvals, main  # noqa: E402
from workshop.boardview import Standing  # noqa: E402
from cli_patch import cli_patch  # noqa: E402
from workshop.engine import APPROVALS, CI_NONE, CI_SETTLE, RESTACKS, RESTACK_STEP, STEP_TIMEOUT, WATCH, ci_state  # noqa: E402
from workshop.keep import fresh  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.settle import SETTLED  # noqa: E402
from workshop.shell import Limited, Offline, ToolError, on_screen  # noqa: E402
from workshop.store import Run  # noqa: E402
from fakes import Case, FakeSource, OnAPr, acted, edited, stacked_on_a_conflict, to_draft  # noqa: E402

NASTY = "feat;touch${IFS}pwned;x"  # git allows it as a branch name


def pasted(command):
    """The files a command makes when pasted into bash, and the words each git in it is given."""
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run(["bash", "-c", 'git() { printf "%s\\n" "$@" >>got; }\n' + command], cwd=folder, capture_output=True)
        return sorted(os.listdir(folder)), Path(folder, "got").read_text(encoding="utf-8").split()


def told(reason):
    """The git command a stop says to run, pasted."""
    return pasted(re.search(r"(?:Run|run) (git .+?) in ", reason)[1])


class FixingCi(OnAPr):
    writes_notes = True

    def start(self, **extra):
        return self.engine.start("r", "ci-7", self.root, "main", load("fix-ci"), self.source, pr=self.URL, fixing=True, **extra)

    def theory(self, run):
        """A new premise each round, judged different, so these loops reach their own limits and no diagnostic is forced."""
        (self.engine.store.files(run) / "premise.md").write_text(f"PREMISE: cause {len(self.tools.prompts)}\n")
        self.tools.replies = ["DIFFERENT | another cause"]

    def agent_says(self, run, verdict):
        self.theory(run)
        (self.engine.store.files(run) / "fix-ci.md").write_text(f"test failed: a typo\n\nVERDICT: {verdict}\n")
        self.tools.statuses[run.agent] = "idle"
        return self.engine.advance(run)

    def test_a_ci_fix_that_clashes_is_merged_unless_the_pr_sits_on_another(self):
        for below, step in (("", "fix-conflict"), ("DE-0", "ci")):
            with self.subTest(below=below):
                self.setUp()
                run = self.agent_says(self.start(), "FIXED")
                if below:
                    delivery = Run(repo="r", key="DE-1", repo_path=str(self.root), base="main", pipeline=load("ticket"), pr=self.URL, below=below, stands="finished")
                    self.engine.save(delivery)
                self.tools.mergeable, self.tools.tips, self.tools.absent = "CONFLICTING", {"main": "newbase"}, frozenset({"newbase"})
                run = self.later(run)
                self.assertEqual((run.stands, run.current["id"]), ("working", step))

    def test_a_fix_that_weakens_a_test_is_sent_back_before_qa_or_a_push(self):
        for commands in ({}, {"qa": "make test"}):
            with self.subTest(commands=commands):
                self.setUp()
                self.tools.test_diffs["origin/their-branch"] = edited("time.sleep(1)")
                run = self.agent_says(self.start(commands=commands), "FIXED")
                self.assertEqual((run.current["id"], run.stands, self.tools.commands, self.tools.pushes), ("fix-ci", "working", [], 0))
                said = (self.engine.store.files(run) / "qa.md").read_text()
                self.assertIn("tests/test_a.py: sleep added to an existing test: `time.sleep(1)`", said)
                self.assertIn("Take each of these out and fix the cause", said)

    def test_a_weakening_you_passed_at_qa_gets_through_the_next_round(self):
        self.tools.test_diffs["origin/their-branch"] = edited("time.sleep(1)")
        run = self.start()
        for _ in range(3):
            run = self.agent_says(run, "FIXED")
        self.assertEqual((run.current["id"], run.stands), ("qa", "stop"))
        run = self.engine.accept(run)
        self.assertEqual((run.current["id"], self.tools.pushes), ("ci", 1))
        self.tools.ci = self.RED
        run = self.later(run)
        self.assertEqual(run.current["id"], "fix-ci")
        run = self.agent_says(run, "FIXED")
        self.assertEqual((run.current["id"], run.stands), ("ci", "working"))

    def test_a_fix_that_changes_check_config_waits_even_on_a_draft(self):
        self.tools.edited_checks["origin/their-branch"] = ["pytest.ini"]
        run = self.agent_says(self.start(), "FIXED")
        self.assertEqual((run.stands, self.tools.pushes), ("wait", 0))
        self.assertIn("The CI fix changes check config: pytest.ini. Check it", run.reason)
        run = self.engine.approve(run)
        self.assertEqual((self.tools.pushes, run.phase), (1, "pushed"))

    def test_a_drafts_fix_is_pushed_and_watched_until_it_passes(self):
        run = self.start()
        self.assertIn("CI is failing on https://example.test/o/r/pull/7", self.tools.prompts[0][1])
        self.assertIn("Don't rerun GitHub Actions or Azure Pipelines checks", self.tools.prompts[0][1])
        run = self.agent_says(run, "FIXED")
        self.assertEqual((self.tools.commits, self.tools.pushes, run.current["id"], run.phase), (["Fix CI on 7"], 1, "ci", "pushed"))
        self.tools.ci = self.RED
        self.assertEqual(self.engine.advance(run).current["id"], "ci")  # too soon to count what CI says
        self.tools.ci = self.GREEN
        run = self.later(run)
        self.assertEqual((run.stands, run.label, self.tools.removed), ("finished", "green", [self.tools.work]))
        self.assertIn("Workshop: ci-7 green", self.tools.notes)

    def test_a_fix_in_the_deliverys_checkout_keeps_the_work_items_name_on_its_workspace(self):
        self.engine.start("r", "DE-7", self.root, "main", {"name": "x", "steps": [{"id": "a", "kind": "agent", "prompt": "build.md"}]}, FakeSource())
        self.start()
        self.assertEqual(self.tools.labels, ["DE-7", "DE-7"])

    def test_once_your_team_can_see_the_pr_the_fix_waits_for_your_go(self):
        self.tools.pr = {"isDraft": False}
        run = self.agent_says(self.start(), "FIXED")
        self.assertEqual((run.stands, run.label, self.tools.pushes), ("wait", "held", 0))
        self.assertEqual(self.tools.reviews, [("p1", "origin/their-branch")])
        self.assertEqual(self.engine.choices(run)[0], [("Push it", "approve", "")])
        run = self.engine.approve(run)
        self.assertEqual(acted(self.engine), [("approve", "ci")])
        self.assertEqual((run.stands, self.tools.pushes, run.phase), ("working", 1, "pushed"))

    def test_saying_what_to_change_sends_it_back_to_the_agent(self):
        self.tools.pr = {"isDraft": False}
        run = self.engine.reject(self.agent_says(self.start(), "FIXED"), "Fix the typo, don't rename it")
        self.assertEqual((run.current["id"], self.tools.pushes), ("fix-ci", 0))
        self.assertIn("Fix the typo", (self.engine.store.files(run) / "feedback.md").read_text())
        self.assertIn("feedback.md", self.tools.prompts[-1][1])

    def test_still_red_goes_back_with_what_failed_then_stops_after_two_rounds(self):
        run = self.agent_says(self.start(), "FIXED")
        self.tools.ci = self.RED
        run = self.later(run)
        self.assertEqual(run.current["id"], "fix-ci")
        self.assertIn("- test: FAILURE https://ci.test/1", (self.engine.store.files(run) / "ci.md").read_text())
        self.assertIn("CI is failing on", self.tools.prompts[-1][1])
        for _ in range(2):
            run = self.later(self.agent_says(run, "FIXED"))
        self.assertEqual(run.stands, "stop")
        self.assertIn("ci still says FAILED after 2 rounds", run.reason)

    def test_a_rerun_pushes_nothing_and_waits_for_the_checks(self):
        self.tools.behind = 0
        run = self.agent_says(self.start(), "RERUN")
        self.assertEqual((run.current["id"], run.phase, self.tools.pushes, self.tools.commands), ("ci", "pushed", 0, []))
        self.tools.ci = [{"name": "test", "state": "IN_PROGRESS", "link": ""}]
        self.assertEqual(self.later(run).stands, "working")

    ACTIONS = {"name": "unit", "state": "FAILURE", "link": "https://github.com/o/r/actions/runs/5/job/6"}
    OTHER = {"name": "other", "state": "ERROR", "link": "https://ci.test/9"}
    PASSED = {"name": "lint", "state": "SUCCESS", "link": "https://github.com/o/r/actions/runs/7"}

    def test_the_failing_checks_are_listed_before_the_first_fix(self):
        self.tools.ci = [self.ACTIONS, self.OTHER, self.PASSED]
        run = self.start()
        listed = (self.engine.store.files(run) / "ci.md").read_text()
        self.assertEqual(listed, f"- unit: FAILURE {self.ACTIONS['link']}\n- other: ERROR https://ci.test/9\n")
        self.assertIn(f"{self.engine.store.files(run) / 'ci.md'}`, which lists checks with their states and links", self.tools.prompts[0][1])

    def test_on_rerun_workshop_reruns_the_failed_actions_checks_only(self):
        self.tools.behind, self.tools.ci = 0, [self.ACTIONS, self.OTHER, self.PASSED]
        run = self.agent_says(self.start(), "RERUN")
        self.assertEqual((self.tools.reruns, run.current["id"]), ([], "ci"))
        run = self.later(run)
        self.assertEqual((self.tools.reruns, run.stands, run.current["id"]), ([[self.ACTIONS["link"]]], "working", "ci"))
        self.assertEqual(self.engine.advance(run).current["id"], "ci")  # the old result is still showing
        self.tools.ci = [self.PASSED]
        self.assertEqual((self.later(run).stands, len(self.tools.reruns)), ("finished", 1))

    def test_on_rerun_workshop_retries_a_failed_azure_build_too(self):
        azure = {"name": "ci-pipeline", "state": "FAILURE", "link": "https://dev.azure.com/org/proj/_build/results?buildId=9"}
        self.tools.behind, self.tools.ci = 0, [azure, self.OTHER, self.PASSED]
        run = self.later(self.agent_says(self.start(), "RERUN"))
        self.assertEqual((self.tools.reruns, run.stands, run.current["id"]), ([[azure["link"]]], "working", "ci"))

    def test_a_rerun_waits_for_the_rest_of_the_workflow(self):
        running = {"name": "e2e", "state": "IN_PROGRESS", "link": "https://github.com/o/r/actions/runs/5/job/8"}
        self.tools.behind, self.tools.ci = 0, [self.ACTIONS, running]
        reran = []

        def rerun(work, links):  # as GitHub refuses
            if any(c["state"] == "IN_PROGRESS" for c in self.tools.ci):
                raise ToolError("gh run failed: this workflow is already running")
            reran.append(links)

        self.tools.rerun_checks = rerun
        run = self.later(self.agent_says(self.start(), "RERUN"))
        self.assertEqual((run.stands, run.current["id"], reran), ("working", "ci", []))
        self.tools.ci = [self.ACTIONS, running | {"state": "SUCCESS"}]
        run = self.later(run)
        self.assertEqual((run.stands, run.current["id"], reran), ("working", "ci", [[self.ACTIONS["link"]]]))

    def test_a_workflow_still_running_at_the_limit_leaves_the_failure_to_the_agent(self):
        self.tools.behind, self.tools.ci = 0, [self.ACTIONS, self.ACTIONS | {"state": "IN_PROGRESS"}]
        run = self.later(self.agent_says(self.start(), "RERUN"), 61 * 60)
        self.assertEqual((run.current["id"], self.tools.reruns, run.rerun_red), ("fix-ci", [], ""))

    def test_a_push_since_the_agent_asked_drops_the_rerun(self):
        self.tools.behind, self.tools.ci = 0, [self.ACTIONS]
        run = self.agent_says(self.start(), "RERUN")
        run.rerun_red = "an older head"
        run = self.later(run)
        self.assertEqual((self.tools.reruns, run.current["id"]), ([], "fix-ci"))

    def test_with_no_failed_actions_check_it_calls_nothing(self):
        for checks in ([self.OTHER, self.PASSED], [self.ACTIONS | {"state": "IN_PROGRESS"}]):
            with self.subTest(checks=checks):
                self.setUp()
                self.tools.behind, self.tools.ci = 0, checks
                run = self.later(self.agent_says(self.start(), "RERUN"))
                self.assertEqual((self.tools.reruns, run.stands), ([], "working"))

    def test_a_fix_reruns_nothing(self):
        self.tools.ci = [self.ACTIONS]
        self.agent_says(self.start(), "FIXED")
        self.assertEqual(self.tools.reruns, [])

    def test_a_rerun_that_fails_stops_the_run(self):
        self.tools.behind, self.tools.ci = 0, [self.ACTIONS]
        self.tools.rerun_checks = mock.Mock(side_effect=ToolError("gh run failed: can't be rerun"))
        run = self.later(self.agent_says(self.start(), "RERUN"))
        self.assertEqual((run.stands, run.current["id"]), ("stop", "ci"))
        self.assertIn("couldn't be rerun: gh run failed", run.reason)
        self.tools.rerun_checks = mock.Mock()
        self.later(self.engine.retry(run))
        self.tools.rerun_checks.assert_called_once()

    def test_a_builder_sent_back_for_red_ci_gets_its_rerun_too(self):
        steps = [{"id": "build", "kind": "agent", "prompt": "build.md"}, {"id": "next", "kind": "agent", "prompt": "build.md"}, {"id": "ci", "kind": "ci"}]
        for told, reran in (("fix-ci.md", [[self.ACTIONS["link"]]]), ("", [])):
            with self.subTest(told=told):
                self.setUp()
                self.tools.ci = [self.ACTIONS]
                run = self.engine.start("r", "DE-7", self.root, "main", {"name": "x", "steps": steps}, self.source)
                run.pr, run.phase, run.next_prompt = self.URL, "", told
                self.tools.statuses[run.agent] = "idle"
                self.engine._prompt_agent(run, run.current)
                (self.engine.store.files(run) / "build.md").write_text("Flaky.\n\nVERDICT: RERUN\n")
                self.tools.statuses[run.agent] = "idle"
                run = self.engine.advance(run)
                (self.engine.store.files(run) / "next.md").write_text("Done.\n")
                self.tools.statuses[run.agent] = "idle"
                run = self.engine.advance(run)
                self.assertEqual((run.current["id"], self.tools.reruns), ("ci", []))
                self.later(run)
                self.assertEqual(self.tools.reruns, reran)

    def test_ci_that_never_finishes_or_never_starts_stops(self):
        for checks, why in (([{"name": "test", "state": "QUEUED", "link": ""}], "hasn't finished after 91 minutes"), ([], "No checks ran")):
            with self.subTest(why=why):
                self.setUp()
                run = self.agent_says(self.start(), "FIXED")
                self.tools.ci = checks
                run = self.later(run, 61 * 60)
                if checks:  # pending is watched for longer first
                    self.assertEqual(run.stands, "working")
                    run = self.later(run, 31 * 60)
                self.assertEqual(run.stands, "stop")
                self.assertIn(why, run.reason)

    def test_what_only_a_person_can_fix_stops_with_the_agents_report(self):
        run = self.agent_says(self.start(), "NEEDS_YOU")
        self.assertEqual((run.stands, self.tools.pushes), ("stop", 0))
        self.assertIn("only a person can do", run.reason)

    def test_someone_elses_push_stops_it_rather_than_go_on(self):
        run = self.agent_says(self.start(), "FIXED")
        self.tools.ci, self.tools.ci_head, self.tools.absent = self.GREEN, "theirs1", frozenset({"theirs1"})
        run = self.later(run)
        self.assertEqual(run.stands, "stop")
        self.assertIn("someone else has pushed", run.reason)

    def pushed(self, **extra):
        run = self.agent_says(self.start(**extra), "FIXED")
        self.tools.ci_head = self.tools.head(self.tools.work)
        return run

    def update(self, head="merged1", parents=()):
        """What workshop merge does to a PR behind its base, then GitHub a moment later, with no checks listed yet."""
        was = self.tools.ci_head
        gap = {"behind": 1, "base": "base1", "branch": "main", "mergeable": "MERGEABLE"}
        merging.update(self.engine, "r", self.URL, was, [], gap, None, "")
        self.tools.parented = self.tools.parented | {head: list(parents) or [was, "base1"]}
        self.tools.ci_head, self.tools.ci = head, []

    def test_workshops_own_update_is_followed_and_its_checks_judged(self):
        for waiting in (True, False):  # the merge may have stopped waiting before the run looks
            with self.subTest(waiting=waiting):
                self.setUp()
                run = self.pushed()
                self.update()
                if not waiting:
                    merging.drop(self.engine, self.URL)
                run = self.later(run)
                self.assertEqual((run.stands, run.current["id"], self.tools.head(self.tools.work)), ("working", "ci", "merged1"))
                run = self.engine.advance(run)  # too soon to say the new commit has no checks
                self.assertEqual((run.stands, run.current["id"]), ("working", "ci"))
                self.tools.ci = self.GREEN
                self.assertEqual(self.later(run).stands, "finished")

    def test_updates_one_on_another_are_followed(self):
        run = self.pushed()
        self.update("merged1")
        self.update("merged2")
        run = self.later(run)
        self.assertEqual((run.stands, self.tools.head(self.tools.work)), ("working", "merged2"))

    def test_red_on_the_updated_head_goes_back_to_the_agent_and_pushes_again(self):
        run = self.pushed()
        self.update()
        run = self.later(run)
        self.tools.ci = self.RED
        run = self.later(run)
        self.assertEqual(run.current["id"], "fix-ci")
        run = self.agent_says(run, "FIXED")
        self.assertEqual((run.stands, run.current["id"], self.tools.pushes), ("working", "ci", 2))

    def test_a_drafts_ci_is_started_on_the_updated_head(self):
        run = self.pushed(commands={"ci": "make ci"})
        self.update()
        self.later(run)
        self.assertEqual(len(self.tools.ci_started), 2)

    def test_a_push_beside_workshops_update_still_stops_it(self):
        run = self.pushed()
        self.update(parents=[self.tools.ci_head, "theirs1"])
        self.tools.absent = frozenset({"merged1"})
        run = self.later(run)
        self.assertEqual(run.stands, "stop")
        self.assertIn("someone else has pushed", run.reason)

    def stopped(self):
        run = self.pushed()
        self.tools.ci, self.tools.ci_head, self.tools.absent = self.GREEN, "theirs1", frozenset({"theirs1"})
        return self.later(run)

    def test_retry_goes_on_from_the_prs_head(self):
        run = self.stopped()
        self.assertEqual([command for _, command, _ in self.engine.choices(run)[0]], ["retry", "override"])
        run = self.engine.retry(run, "That was me")
        self.assertEqual(acted(self.engine), [("retry", "ci")])
        self.assertEqual((run.stands, self.tools.head(self.tools.work)), ("working", "theirs1"))
        self.assertIn("That was me", (self.engine.store.files(run) / "answers.md").read_text())
        self.assertEqual(self.later(run).stands, "finished")

    def test_pass_moves_on_from_the_stopped_ci_step(self):
        run = self.engine.accept(self.stopped())
        self.assertEqual(run.stands, "finished")
        self.assertIn(("override", "ci"), acted(self.engine))

    def test_the_lead_agent_cant_clear_it(self):
        run = self.stopped()
        with self.assertRaises(KeyError):
            self.engine.answer(run, "Carry on", who="The Operator", person=False)
        self.assertEqual(self.later(self.engine.retry(run, "Carry on", person=False)).stands, "stop")
        self.assertNotEqual(self.tools.head(self.tools.work), "theirs1")

    def test_a_checkout_that_cant_move_stops_with_why(self):
        run = self.pushed()
        self.update()
        with mock.patch.object(self.tools, "follow_pr", side_effect=ToolError("local changes to a.py")):
            run = self.later(run)
        self.assertEqual(run.stands, "stop")
        self.assertIn("local changes to a.py", run.reason)

    def test_a_pr_workshop_delivered_is_fixed_in_its_checkout_which_stays(self):
        delivery = Run(repo="r", key="7", repo_path=str(self.root), base="main", pipeline=to_draft(), worktree=str(self.root / "delivered"), branch="workshop/7", pr=self.URL, stands="finished")
        (self.root / "delivered").mkdir()
        self.engine.store.save(delivery)
        run = self.agent_says(self.start(), "FIXED")
        self.assertEqual((run.worktree, run.branch, run.pane, self.tools.worktrees), (str(self.root / "delivered"), "workshop/7", "p2", 0))
        self.tools.ci = self.GREEN
        run = self.later(run)
        self.assertEqual((run.label, self.tools.removed, self.tools.closed_workspaces, self.tools.closed), ("green", [], [], ["p2"]))

    def test_a_rebased_fix_replaces_only_workshops_own_branch(self):
        for branch, forced, pushes in (("workshop/de-7", ["workshop/de-7"], 0), ("their-branch", [], 1)):
            with self.subTest(branch):
                self.setUp()
                self.tools.work.mkdir()
                self.tools.pr_worktree = lambda repo, number, base, branch=branch: (self.tools.work, branch)
                self.tools.tips, self.tools.made, self.tools.ancestor = {branch: "old"}, ["old"], False
                run = self.agent_says(self.start(), "FIXED")
                self.assertEqual((getattr(self.tools, "forced", []), self.tools.pushes, run.current["id"]), (forced, pushes, "ci"))

    def test_your_own_checkout_is_never_taken_over(self):
        self.tools.pr_worktree = lambda repo, number, base: (self.root, "my-branch")
        run = self.start()
        self.assertEqual(run.stands, "stop")
        self.assertIn(f"my-branch is checked out in {self.root}", run.reason)

    def test_one_failure_is_enough_and_skipped_checks_pass(self):
        self.assertEqual([ci_state(c) for c in ([], [{"state": "SUCCESS"}, {"state": "NEUTRAL"}, {"state": "SKIPPED"}], [{"state": "PENDING"}, {"state": "SUCCESS"}], [{"state": "IN_PROGRESS"}, {"state": "ERROR"}])], ["none", "passed", "pending", "failed"])

class ThreePushes(OnAPr):
    """A watched PR whose CI fixes don't work."""

    writes_notes = True

    def setUp(self):
        super().setUp()
        self.engine.keep_watched(self.URL, fresh("r", "7", self.now))
        self.tools.tips = {"their-branch": "before"}
        self.tools.ci = self.RED

    start, agent_says, theory = FixingCi.start, FixingCi.agent_says, FixingCi.theory

    def tried(self, run, said):
        self.theory(run)
        (self.engine.store.files(run) / "fix-ci.md").write_text(f"## Handover\n- {said}\n\nVERDICT: FIXED\n")
        self.tools.statuses[run.agent] = "idle"
        return self.later(self.engine.advance(run))

    def stuck(self):
        run = self.start()
        for said in ("Fixed the typo", "Pinned the version", "Raised the timeout"):
            run = self.tried(run, said)
        return run

    def pushes(self):
        return len(self.engine.watched(self.URL)["pushes"].get("ci", []))

    def test_a_watched_fixs_push_notes_who_approved_its_pr_under_the_deliverys_key(self):
        self.tools.standing = {self.URL: ["ana"]}
        self.agent_says(self.start(), "FIXED")
        entry = self.engine.store.read(APPROVALS)[self.URL]
        self.assertEqual((self.tools.pushes, entry["key"], entry["had"]), (1, "7", ["ana"]))

    def test_after_the_third_it_stops_listing_each_try_and_starts_no_agent(self):
        run = self.stuck()
        self.assertEqual((run.stands, self.tools.pushes, len(self.tools.prompts)), ("stop", 3, 3))
        self.assertTrue(run.reason.startswith("watch: three pushes haven't settled CI. See "))
        report = (self.engine.store.files(run) / "ci.md").read_text()
        for number, said in enumerate(("Fixed the typo", "Pinned the version", "Raised the timeout"), 1):
            self.assertIn(f"- Try {number}, commit one. Stayed red: test.\n  - {said}", report)
        self.assertEqual(lead.stopped(run), "")

    def test_red_on_workshops_update_counts_against_the_push_under_it(self):
        run = self.start()
        self.tools.ci = [{**self.RED[0], "state": "PENDING"}]  # the update lands before any check of the push ends
        run = self.tried(run, "PATH was wrong")
        self.assertEqual(self.engine.watched(self.URL)["pushes"]["ci"][-1]["red"], [])
        ours = self.tools.head(self.tools.work)
        self.engine.store.write("updates.json", {self.URL: [[ours, "base1"]]})
        self.tools.parented, self.tools.ci_head, self.tools.ci = {"merged1": [ours, "base1"]}, "merged1", self.RED
        self.later(self.later(run))
        self.assertEqual(self.engine.watched(self.URL)["pushes"]["ci"][-1]["red"], ["test"])

    def test_a_fourth_push_is_refused_whatever_got_it_there(self):
        self.stuck()
        self.tools.pr = {"isDraft": False}
        run = self.agent_says(self.engine.start("r", "ci-7", self.root, "main", load("fix-ci"), self.source, restart=True, pr=self.URL, fixing=True), "FIXED")
        self.assertEqual((run.stands, self.tools.pushes), ("wait", 3))
        run = self.engine.approve(run)
        self.assertEqual((run.stands, self.tools.pushes), ("stop", 3))
        self.assertIn("won't push a fourth", run.reason)
        self.assertEqual(self.engine.store.load("r", "ci-7").stands, "stop")

    def test_a_retry_that_isnt_yours_keeps_the_count(self):
        run = self.stuck()
        self.tools.behind = 0  # it's all pushed, so the retry only looks at CI again
        run = self.later(self.engine.retry(run, "Try again", person=False))
        self.assertEqual((run.stands, self.pushes(), self.tools.pushes, len(self.tools.prompts)), ("stop", 3, 3, 3))
        self.assertIn("watch: three pushes", run.reason)

    def test_your_retry_gives_the_issue_its_pushes_back(self):
        run = self.stuck()
        self.tools.behind = 0
        run = self.engine.retry(run)
        self.assertEqual(self.pushes(), 0)
        self.assertEqual(self.later(run).current["id"], "fix-ci")

    def test_your_push_it_keeps_the_count(self):
        self.tools.pr = {"isDraft": False}
        self.engine.approve(self.agent_says(self.start(), "FIXED"))
        self.assertEqual(self.pushes(), 1)

    def test_each_push_says_what_it_was_for_and_how_to_undo_it(self):
        run = self.tried(self.start(), "Fixed")
        pushed = next(e for e in self.engine.store.events(run) if e["type"] == "pushed")
        self.assertEqual((pushed["issue"], pushed["commit"], pushed["undo"]), ("ci", "one", ["git revert -m 1 one"]))
        self.assertEqual(self.engine.watched(self.URL)["heads"], ["before", "one"])

    def test_an_unwatched_pr_stops_at_its_round_limit_as_before(self):
        self.engine.store.write(WATCH, {})
        run = self.stuck()
        self.assertIn("ci still says FAILED after 2 rounds", run.reason)
        self.assertEqual(self.engine.store.read(WATCH), {})

    def test_a_pr_that_isnt_open_is_never_pushed_to(self):
        self.tools.pr = {"state": "MERGED"}
        run = self.agent_says(self.start(), "FIXED")
        self.assertEqual((run.stands, self.tools.pushes), ("stop", 0))
        self.assertIn("The PR is merged, so workshop won't push to it", run.reason)

class StopOnMerge(OnAPr):
    """A delivery's PR ends while a fix is at work in its checkout."""

    start = FixingCi.start

    def setUp(self):
        super().setUp()
        (self.root / "delivered").mkdir()
        self.delivery = Run(repo="r", key="7", repo_path=str(self.root), base="main", pipeline=to_draft(), worktree=str(self.root / "delivered"), branch="workshop/7", pane="p1", pr=self.URL, stands="finished")
        self.engine.store.save(self.delivery)

    def ends(self, state):
        self.tools.pr = {"state": state, "isDraft": False, "headRefOid": "one", "reviewDecision": "", "baseRefName": "main", "body": "", "mergeCommit": {"oid": "m"}, "mergedBy": {"login": "me"}}
        self.engine.land(self.engine.store.load("r", "7"))
        return self.engine.store.load("r", "ci-7"), self.engine.store.load("r", "7")

    def test_a_merge_or_close_ends_the_fix_and_only_then_goes_the_checkout(self):
        for state in ("MERGED", "CLOSED"):
            with self.subTest(state=state):
                self.setUp()
                run = self.start()
                self.tools.removed.clear()
                fix, delivery = self.ends(state)
                self.assertEqual((fix.stands, fix.landed, fix.worktree, delivery.landed), ("finished", state.lower(), "", state.lower()))
                self.assertEqual((self.tools.closed, self.tools.removed), (["p2"], [self.root / "delivered"]))
                self.assertEqual(self.engine.advance(fix).landed, state.lower())
                self.assertEqual(self.tools.pushes, 0)

    def test_the_end_of_a_fix_puts_the_deliverys_own_token_back_in_the_shared_settings(self):
        self.tools.read_token = "t"
        self.start()
        self.tools.kinds.clear()
        self.ends("MERGED")
        self.assertEqual((self.tools.kinds, json.loads(self.tools.local)["env"]), ([("keep", True)], {"GH_TOKEN": "read"}))

    def test_a_command_in_flight_is_stopped(self):
        run = self.engine.start("r", "ci-7", self.root, "main", load("fix-ci"), self.source, pr=self.URL, fixing=True, commands={"qa": "make test"})
        (self.engine.store.files(run) / "fix-ci.md").write_text("VERDICT: FIXED\n")
        self.tools.statuses[run.agent] = "idle"
        self.assertEqual(self.engine.advance(run).current["id"], "qa")
        fix, _ = self.ends("CLOSED")
        self.assertEqual((self.tools.stopped, fix.command_pid, self.tools.pushes), ([4242], 0, 0))

    def test_the_delivery_keeps_its_checkout_when_the_fix_ends(self):
        self.start()
        self.engine._end_fixes(self.URL, "merged")
        self.assertEqual((self.tools.removed, self.tools.closed_workspaces, self.engine.store.load("r", "7").worktree), ([], [], str(self.root / "delivered")))

class GoneCheckout(OnAPr):
    """A delivery's record still names a checkout that has been removed, and a fix on its PR makes its own."""

    FIXES = (("ci-7", "fix-ci"), ("conflict-7", "fix-conflict"))

    def deliver(self):
        self.gone = str(self.root / "delivered")
        self.engine.store.save(Run(repo="r", key="7", repo_path=str(self.root), base="main", pipeline=to_draft(), worktree=self.gone, branch="workshop/7", pr=self.URL, stands="finished"))

    def start(self, key, pipeline, restart=False):
        return self.engine.start("r", key, self.root, "main", load(pipeline), self.source, pr=self.URL, fixing=True, resolving=key.startswith("conflict"), restart=restart)

    def recovered(self, run, pipeline):
        self.assertEqual((run.stands, run.phase, run.current["id"], run.worktree, run.branch), ("working", "prompted", pipeline, str(self.tools.work), "their-branch"), run.reason)
        self.assertTrue(Path(run.worktree).is_dir())

    def went(self):
        return [e["path"] for e in self.engine.store.history() if e["type"] == "worktree_gone"]

    def test_a_fix_doesnt_take_a_checkout_that_has_gone(self):
        for key, pipeline in self.FIXES:
            with self.subTest(pipeline):
                self.setUp()
                self.deliver()
                self.recovered(self.start(key, pipeline), pipeline)

    def test_a_checkout_removed_under_a_fix_is_made_again(self):
        for key, pipeline in self.FIXES:
            with self.subTest(pipeline):
                self.setUp()
                self.deliver()
                Path(self.gone).mkdir()
                run = self.start(key, pipeline)
                Path(self.gone).rmdir()
                self.tools.statuses[run.agent] = "gone"
                self.recovered(self.engine.advance(run), pipeline)
                self.assertEqual(self.went(), [self.gone])

    def test_a_fix_run_again_after_one_that_ended_makes_the_checkout_again(self):
        for key, pipeline in self.FIXES:
            with self.subTest(pipeline):
                self.setUp()
                self.deliver()
                self.engine.store.save(Run(repo="r", key=key, repo_path=str(self.root), base="main", pipeline=load(pipeline), worktree=self.gone, branch="workshop/7", pr=self.URL, fixing=True, stands="finished"))
                self.recovered(self.start(key, pipeline, restart=True), pipeline)
                self.assertEqual(self.went(), [self.gone])

    def test_a_retry_of_a_fix_held_on_a_checkout_that_has_gone_makes_it_again(self):
        for key, pipeline in self.FIXES:
            with self.subTest(pipeline):
                self.setUp()
                self.deliver()
                held = Run(repo="r", key=key, repo_path=str(self.root), base="main", pipeline=load(pipeline), worktree=self.gone, branch="workshop/7", pr=self.URL, fixing=True, stands="stop")
                self.engine.store.save(held)
                self.recovered(self.engine.retry(held), pipeline)
                self.assertEqual(self.went(), [self.gone])

    def test_a_checkout_removed_under_a_pr_review_is_made_again(self):
        self.deliver()
        self.tools.work.mkdir()
        delivery = self.engine.store.load("r", "7")
        delivery.worktree = str(self.tools.work)  # `wt switch pr:<N>` gives a review the delivery's checkout
        self.engine.store.save(delivery)
        run = self.engine.start("r", "pr-7", self.root, "main", load("review"), self.source, pr=self.URL)
        self.assertEqual((run.reviewing, run.worktree), (True, str(self.tools.work)), run.reason)
        self.tools.work.rmdir()
        self.tools.statuses[run.agent] = "gone"
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.phase, run.worktree), ("working", "prompted", str(self.tools.work)), run.reason)
        self.assertTrue(self.tools.work.is_dir())
        self.assertEqual(self.went(), [str(self.tools.work)])

    def test_a_pane_another_run_records_stays_open(self):
        self.deliver()
        Path(self.gone).mkdir()
        run = self.start(*self.FIXES[0])
        delivery = self.engine.store.load("r", "7")
        delivery.pane = run.pane
        self.engine.store.save(delivery)
        Path(self.gone).rmdir()
        self.tools.statuses[run.agent] = "gone"
        self.engine.advance(run)
        self.assertNotIn(delivery.pane, self.tools.closed)

class FixingConflicts(OnAPr):
    writes_notes = True


    SIDES = "## Needs you\n- app.py: main has `retry(3)`, this branch `retry(5)`. Both change the same behaviour. I'd keep 5.\n"

    def start(self, **extra):
        return self.engine.start("r", "conflict-7", self.root, "main", load("fix-conflict"), self.source, pr=self.URL, fixing=True, resolving=True, **extra)

    def agent_says(self, run, verdict, report="Merged.\n"):
        (self.engine.store.files(run) / "fix-conflict.md").write_text(f"{report}\nVERDICT: {verdict}\n")
        self.tools.statuses[run.agent] = "idle"
        return self.engine.advance(run)

    def test_a_conflict_resolved_is_checked_pushed_and_watched_until_it_passes(self):
        run = self.start(commands={"qa": "make test"})
        self.assertIn("git fetch --no-tags origin +refs/heads/main:refs/remotes/origin/main", self.tools.prompts[0][1])
        self.assertIn("git merge refs/remotes/origin/main", self.tools.prompts[0][1])
        run = self.agent_says(run, "FIXED")
        self.assertEqual((run.current["id"], self.tools.commands, self.tools.pushes), ("qa", ["make test"], 0))
        (self.engine.store.files(run) / "qa.exit").write_text("0\n")
        run = self.engine.advance(run)
        self.assertEqual((self.tools.commits, self.tools.pushes, run.current["id"]), (["Resolve conflicts on 7"], 1, "ci"))
        self.tools.ci = self.GREEN
        self.assertEqual(self.later(run).label, "green")

    update = FixingCi.update

    def test_a_base_that_moves_into_a_new_clash_goes_back_to_the_runs_own_step(self):
        run = self.agent_says(self.start(), "FIXED")
        steps = [s["id"] for s in run.pipeline["steps"]]
        self.tools.mergeable, self.tools.tips, self.tools.absent = "CONFLICTING", {"main": "newbase"}, frozenset({"newbase"})
        run = self.later(run)
        self.assertEqual((run.current["id"], [s["id"] for s in run.pipeline["steps"]], run.base_tip), ("fix-conflict", steps, "newbase"))

    def test_an_update_long_after_the_push_waits_for_its_checks_before_saying_there_are_none(self):
        run = self.agent_says(self.start(), "FIXED")
        self.tools.ci_head = self.tools.head(self.tools.work)
        self.update()
        run = self.later(run, CI_NONE + 1)  # the look that finds the update
        run = self.later(run)  # no checks yet on a commit only just seen
        self.assertEqual((run.stands, run.current["id"]), ("working", "ci"))
        self.assertEqual(self.later(run, CI_NONE).stands, "finished")

    def test_a_skip_the_base_brings_in_doesnt_block_and_one_the_resolution_adds_does(self):
        run = self.start()
        self.tools.test_diffs = {"origin/their-branch": edited("@unittest.skip('theirs')")}  # nothing new against the base
        self.assertEqual(self.agent_says(run, "FIXED").current["id"], "ci")
        self.setUp()
        run = self.start()
        self.tools.test_diffs = {"origin/their-branch": edited("@unittest.skip('theirs')", "time.sleep(1)"), run.base_tip: edited("time.sleep(1)")}
        run = self.agent_says(run, "FIXED")
        self.assertEqual((run.current["id"], run.flagged_tests, self.tools.pushes), ("fix-conflict", ["tests/test_a.py: time.sleep(1)"], 0))

    def test_a_skip_the_resolution_adds_to_a_file_only_one_side_has_blocks(self):
        for lacks in ("origin/their-branch", "base"):
            with self.subTest(lacks=lacks):
                self.setUp()
                self.tools.tips = {"main": "base"}
                run = self.start()
                has = "base" if lacks != "base" else "origin/their-branch"
                whole = edited("@unittest.skip('mine')").replace("--- a/tests/test_a.py", "--- /dev/null")
                self.tools.test_diffs = {has: edited("@unittest.skip('mine')"), lacks: whole}
                run = self.agent_says(run, "FIXED")
                self.assertEqual((run.current["id"], run.flagged_tests), ("fix-conflict", ["tests/test_a.py: @unittest.skip('mine')"]))

    def test_only_check_config_the_resolution_itself_changes_waits(self):
        run = self.start()
        self.tools.edited_checks = {"origin/their-branch": ["pytest.ini", "tox.ini"], run.base_tip: ["tox.ini"]}
        run = self.agent_says(run, "FIXED")
        self.assertEqual((run.stands, self.tools.pushes), ("wait", 0))
        self.assertIn("The conflict fix changes check config: tox.ini. Check it", run.reason)

    def test_a_conflict_sent_to_you_pushes_nothing_and_shows_both_sides(self):
        run = self.agent_says(self.start(), "NEEDS_YOU", self.SIDES)
        self.assertEqual((run.stands, self.tools.pushes, self.tools.commits), ("stop", 0, []))
        self.assertIn("A conflict needs your call", run.reason)
        self.assertIn("main has `retry(3)`, this branch `retry(5)`", (self.engine.store.files(run) / "fix-conflict.md").read_text())
        self.assertEqual(lead.stopped(run), "")

    def test_the_next_conflict_gets_nothing_that_was_said_or_found_about_the_last(self):
        run = self.agent_says(self.start(), "NEEDS_YOU", self.SIDES)
        run = self.agent_says(self.engine.retry(run, "Keep the base's side of app.py"), "FIXED")
        files = self.engine.store.files(run)
        for name in ("feedback.md", "qa.md"):
            (files / name).write_text("about the first")
        self.tools.ci = self.GREEN
        self.assertEqual(self.later(run).label, "green")
        self.start(restart=True)
        for name in ("answers", "feedback", "qa", "ci"):
            with self.subTest(name):
                self.assertEqual(((files / f"{name}.md").exists(), (files / f"{name}-1.md").exists()), (False, True))
        self.assertIn("Keep the base's side", (files / "answers-1.md").read_text())

    def test_a_merge_left_unfinished_commits_and_pushes_nothing(self):
        self.tools.in_merge = True
        run = self.agent_says(self.start(), "FIXED")
        self.assertEqual((run.stands, self.tools.commits, self.tools.pushes), ("stop", [], 0))
        self.assertIn("A merge is still in progress", run.reason)

    def test_a_fix_without_the_base_merged_in_is_never_pushed_or_ended_green(self):
        for verdict in ("FIXED", "NEEDS_YOU"):
            with self.subTest(verdict):
                self.setUp()
                self.tools.tips, self.tools.ancestor = {"main": "base"}, False
                run = self.agent_says(self.start(), verdict)
                if verdict == "NEEDS_YOU":
                    run = self.engine.accept(run)
                self.assertEqual((run.stands, self.tools.commits, self.tools.pushes), ("stop", [], 0))
                self.assertIn("origin/main isn't merged into this branch", run.reason)
                self.assertIn("git merge refs/remotes/origin/main ", run.reason)
                self.assertEqual(lead.stopped(run), "")
        self.tools.ancestor = True  # merged by hand
        self.assertEqual(self.engine.retry(run).current["id"], "ci")
        self.assertEqual(self.tools.pushes, 1)

    def test_the_command_that_merges_the_base_runs_nothing_in_its_name(self):
        self.tools.tips, self.tools.ancestor = {"main": "base"}, False
        run = self.start()
        run.base = NASTY
        run = self.agent_says(run, "FIXED")
        self.assertEqual(told(run.reason), (["got"], ["merge", f"refs/remotes/origin/{NASTY}"]))

    def test_the_base_to_merge_is_the_one_there_when_the_fix_started(self):
        self.tools.tips = {"main": "then"}
        run = self.start()
        self.tools.tips = {"main": "later"}
        with mock.patch.object(self.tools, "contains", side_effect=lambda work, commit: commit == "then"):
            self.agent_says(run, "FIXED")
        self.assertEqual(self.tools.pushes, 1)

    def test_an_open_prs_resolved_conflict_waits_for_your_go(self):
        self.tools.pr = {"isDraft": False}
        run = self.agent_says(self.start(), "FIXED")
        self.assertEqual((run.stands, self.tools.pushes), ("wait", 0))
        self.assertIn("The conflict fix is ready", run.reason)

    def fixed_alone(self, acts, config=False):
        """A resolved conflict on an open PR, with `[lead] act` set to acts. With config, the fix changes `tox.ini`."""
        self.engine.acts = frozenset(acts)
        self.tools.pr = {"isDraft": False}
        run = self.start()
        if config:
            self.tools.edited_checks = {"origin/their-branch": ["tox.ini"], run.base_tip: ["tox.ini"]}
        return self.agent_says(run, "FIXED")

    def test_with_fix_in_act_an_open_prs_resolved_conflict_pushes_without_your_go(self):
        run = self.fixed_alone({"fix"})
        self.assertEqual((run.stands, run.phase, self.tools.pushes), ("working", "pushed", 1))
        self.assertEqual([(e["act"], e["pr"]) for e in self.engine.store.history() if e["type"] == "lead_acted"], [("fix", self.URL)])

    def test_with_fix_in_act_these_conflict_fixes_still_wait_for_your_go(self):
        for why, acts in (("config", {"fix"}), ("stacked", {"fix"}), ("stacked on GitHub", {"fix"}), ("stack unread", {"fix"}), ("no fix", {"merge", "resume"})):
            with self.subTest(why=why):
                self.setUp()
                if why == "stacked":
                    self.engine.start("r", "DE-8", self.root, "main", load("fix-ci"), self.source, pr=self.URL, below="DE-6")
                self.tools.stacked = {"stacked on GitHub": True, "stack unread": ToolError("gh: HTTP 502")}.get(why, False)
                run = self.fixed_alone(acts, config=why == "config")
                self.assertEqual((run.stands, self.tools.pushes), ("wait", 0))
                self.assertNotIn("lead_acted", [e["type"] for e in self.engine.store.history()])

    def test_with_fix_in_act_a_stack_read_that_goes_offline_pushes_nothing_until_the_next_tick(self):
        self.tools.stacked = Offline("gh: offline")
        run = self.fixed_alone({"fix"})
        self.assertEqual((run.stands, run.phase, self.tools.pushes), ("working", "", 0))
        self.tools.stacked = False
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.phase, self.tools.pushes), ("working", "pushed", 1))

    def commanded(self, run, command, *words):
        """One command, run through the CLI's main against this engine."""
        with mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(self.root / "config.toml"), "XDG_STATE_HOME": str(self.root / "xdg")}), cli_patch("Engine", return_value=self.engine), contextlib.redirect_stdout(io.StringIO()):
            (self.root / "config.toml").write_text("[repos]\n", encoding="utf-8")
            code = main([command, run.key, *words])
        self.assertEqual(code, 0)
        return self.engine.store.find(run.key)

    def waiting_for_your_go(self):
        self.tools.pr = {"isDraft": False}
        return self.agent_says(self.start(), "FIXED")

    def test_your_go_at_a_ci_stop_is_kept_whether_or_not_the_push_stops(self):
        for state, status in (("OPEN", "working"), ("CLOSED", "stop")):
            with self.subTest(state=state):
                self.setUp()
                run = self.waiting_for_your_go()
                self.tools.pr = {"isDraft": False, "state": state}
                self.assertEqual(self.engine.approve(run).stands, status)
                self.assertEqual([(e["act"], e["answer"]) for e in answers.entries(self.engine.store)], [("approve", "approve")])

    def test_approve_pushes_the_conflict_fix_once(self):
        run = self.commanded(self.waiting_for_your_go(), "approve")
        self.assertEqual(self.tools.pushes, 1)
        self.assertNotEqual(run.stands, "wait")
        self.assertEqual(acted(self.engine), [("approve", "ci")])

    def test_send_to_at_that_stop_sends_the_fix_back_and_pushes_nothing(self):
        for text in ("push", "yes"):
            with self.subTest(text=text):
                self.setUp()
                run = self.commanded(self.waiting_for_your_go(), "send-to", "fix-conflict", text)
                self.assertEqual((self.tools.pushes, run.current["id"]), (0, "fix-conflict"))
                self.assertIn(text, (self.engine.store.files(run) / "feedback.md").read_text())
                self.assertEqual(acted(self.engine), [("reject", "ci")])

    def test_the_engines_own_answer_never_pushes_at_a_stop_that_offers_options(self):
        run = self.waiting_for_your_go()
        with self.assertRaisesRegex(KeyError, "isn't waiting for an answer"):
            self.engine.answer(run, "Push it", who="The Operator", person=False)
        self.assertEqual(self.tools.pushes, 0)

    def test_a_repo_with_no_ci_ends_once_its_clear_none_is_coming(self):
        run = self.agent_says(self.start(), "FIXED")
        self.assertEqual(self.later(run).stands, "working")
        self.assertEqual(self.later(run, CI_NONE).label, "green")

    def test_still_red_goes_back_with_what_failed_then_stops_after_two_rounds(self):
        run = self.agent_says(self.start(), "FIXED")
        self.tools.ci = self.RED
        run = self.later(run)
        self.assertEqual(run.current["id"], "fix-conflict")
        self.assertIn("conflicts with its base branch", self.tools.prompts[-1][1])
        for _ in range(2):
            run = self.later(self.agent_says(run, "FIXED"))
        self.assertEqual(run.stands, "stop")
        self.assertIn("ci still says FAILED after 2 rounds", run.reason)

class MovedBeforeThePush(OnAPr):
    """The PR's head moves while a conflict fix hasn't pushed yet."""

    start, agent_says = FixingConflicts.start, FixingConflicts.agent_says
    BRANCHES = ("their-branch", "workshop/de-7")

    def on(self, branch):
        self.setUp()
        self.branch = branch
        self.tools.work.mkdir()
        self.tools.pr_worktree = lambda repo, number, base: (self.tools.work, branch)
        self.tools.tips = {branch: "start"}

    def update(self, head="merged1", was="start", parents=()):
        gap = {"behind": 1, "base": "base1", "branch": "main", "mergeable": "MERGEABLE"}
        merging.update(self.engine, "r", self.URL, was, [], gap, None, "")
        self.moved(head, parents or [was, "base1"])

    def moved(self, head, parents=("start",)):
        self.tools.parented = self.tools.parented | {head: list(parents)}
        self.tools.absent = self.tools.absent | {head}
        self.tools.tips[self.branch] = head

    def sent(self):
        return getattr(self.tools, "merged_in", []), self.tools.pushes, getattr(self.tools, "forced", [])

    def foreign(self, branch="their-branch"):
        self.on(branch)
        run = self.start()
        self.moved("theirs1")
        return self.agent_says(run, "FIXED")

    def test_workshops_update_is_merged_in_and_pushed_and_its_checks_watched(self):
        for branch in self.BRANCHES:
            with self.subTest(branch):
                self.on(branch)
                run = self.start()
                self.update()
                run = self.agent_says(run, "FIXED")
                self.assertEqual((run.stands, run.current["id"], run.phase, *self.sent()), ("working", "ci", "pushed", ["merged1"], 1, []))
                self.tools.ci = self.GREEN
                self.assertEqual(self.later(run).label, "green")

    def test_a_forged_update_or_one_that_cant_be_compared_stops_with_nothing_pushed(self):
        def uncompared(*args):
            raise Uncompared("no clone")

        for said, forged, took_base in (("which workshop didn't put there", ("merged1",), None), ("no clone", (), uncompared)):
            with self.subTest(said):
                self.on("their-branch")
                run = self.start()
                self.update()
                self.tools.forged = forged
                if took_base:
                    self.tools.took_base = took_base
                run = self.agent_says(run, "FIXED")
                self.assertEqual((run.stands, *self.sent()), ("stop", [], 0, []))
                self.assertIn(said, run.reason)
                if took_base:  # the go waits, as nothing says the update is forged
                    self.assertIn(self.URL, self.engine.store.read("merging.json"))

    def test_an_update_while_it_waits_at_push_it_is_merged_in_by_your_go(self):
        self.on("their-branch")
        self.tools.pr = {"isDraft": False}
        run = self.agent_says(self.start(), "FIXED")
        self.update()
        run = self.engine.approve(run)
        self.assertEqual((run.stands, run.phase, *self.sent()), ("working", "pushed", ["merged1"], 1, []))

    def test_several_updates_in_a_row_are_all_followed(self):
        self.on("their-branch")
        run = self.start()
        self.update("merged1")
        self.update("merged2", "merged1")
        run = self.agent_says(run, "FIXED")
        self.assertEqual((run.phase, *self.sent()), ("pushed", ["merged2"], 1, []))

    def test_an_update_that_wont_merge_stops_with_nothing_pushed(self):
        self.on("workshop/de-7")
        run = self.start()
        self.update()
        self.tools.merge_fails = True
        run = self.agent_says(run, "FIXED")
        self.assertEqual((run.stands, *self.sent()), ("stop", [], 0, []))
        self.assertIn("Merge conflict in a.py", run.reason)
        self.assertEqual(lead.stopped(run), "")
        with self.assertRaises(KeyError):
            self.engine.accept(run)

    def test_the_command_that_merges_the_prs_head_runs_nothing_in_the_name(self):
        self.on(NASTY)
        run = self.start()
        self.update()
        self.tools.merge_fails = True
        run = self.agent_says(run, "FIXED")
        self.assertEqual(told(run.reason), (["got"], ["merge", f"refs/remotes/origin/{NASTY}"]))

    def test_a_head_workshop_didnt_record_stops_before_anything_is_pushed(self):
        for branch in self.BRANCHES:
            for beside in (False, True):
                with self.subTest(branch=branch, beside=beside):
                    self.on(branch)
                    run = self.start()
                    if beside:
                        self.update(parents=["start", "theirs1"])
                    else:
                        self.moved("theirs1")
                    run = self.agent_says(run, "FIXED")
                    self.assertEqual((run.stands, *self.sent()), ("stop", [], 0, []))
                    self.assertIn("someone else has pushed", run.reason)

    def test_only_you_can_clear_that_stop(self):
        run = self.foreign()
        self.assertEqual([command for _, command, _ in self.engine.choices(run)[0]], ["retry", "override"])
        self.assertEqual(lead.stopped(run), "")
        with self.assertRaises(KeyError):
            self.engine.answer(run, "Carry on", who="The Operator", person=False)

    def test_retry_merges_the_prs_head_in_pushes_and_watches(self):
        for branch in self.BRANCHES:
            with self.subTest(branch):
                run = self.foreign(branch)
                run = self.engine.retry(run, "That was me")
                self.assertEqual((run.stands, run.phase, *self.sent()), ("working", "pushed", ["theirs1"], 1, []))
                self.assertIn("That was me", (self.engine.store.files(run) / "answers.md").read_text())

    def test_retry_where_you_pushed_the_fix_yourself_follows_the_head(self):
        run = self.foreign()
        self.tools.behind, self.tools.ci_head = 0, "theirs1"
        run = self.engine.retry(run, "I pushed both")
        self.assertEqual((run.stands, run.phase, self.tools.head(self.tools.work), self.tools.pushes), ("working", "pushed", "theirs1", 0))

    def test_a_retry_that_cant_merge_stops_again_with_only_a_retry(self):
        run = self.foreign()
        self.tools.merge_fails = True
        run = self.engine.retry(run, "That was me")
        self.assertEqual((run.stands, self.tools.pushes), ("stop", 0))
        self.assertEqual([command for _, command, _ in self.engine.choices(run)[0]], ["retry"])

    def test_pass_moves_on_without_pushing(self):
        run = self.foreign()
        run = self.engine.accept(run)
        self.assertEqual((run.stands, *self.sent()), ("finished", [], 0, []))

    def test_pass_stays_refused_at_another_stop_before_the_push(self):
        self.on("their-branch")
        self.tools.ancestor = False
        run = self.agent_says(self.start(), "FIXED")
        self.assertIn("isn't merged into this branch", run.reason)
        self.assertEqual([command for _, command, _ in self.engine.choices(run)[0]], ["retry"])
        with self.assertRaises(KeyError):
            self.engine.accept(run)


class ForgettingUpdates(OnAPr):
    """updates.json keeps only PRs that are still open."""

    OTHER = "https://example.test/o/r/pull/8"

    def setUp(self):
        super().setUp()
        self.engine.store.write("updates.json", {self.URL: [["a", "base1"]], self.OTHER: [["b", "base1"]]})
        self.states, self.read = {self.URL: "OPEN", self.OTHER: "OPEN"}, []
        self.tools.pr_state = self.state

    def state(self, url):
        self.read.append(url)
        if self.states[url] == "unreadable":
            raise ToolError("gh failed")
        return {"state": self.states[url]}

    def look(self, seconds=0):
        self.now += seconds
        merging.forget_updates(self.engine)
        return list(self.engine.store.read("updates.json"))

    def test_an_open_prs_updates_are_kept_and_each_is_asked_about_once_an_hour(self):
        for _ in range(4):
            self.assertEqual(self.look(60), [self.URL, self.OTHER])
        self.assertEqual(self.read, [self.URL, self.OTHER])

    def test_a_pr_that_merges_or_closes_later_is_forgotten(self):
        for state in ("MERGED", "CLOSED"):
            with self.subTest(state):
                self.setUp()
                self.look()
                self.look()
                self.states[self.URL] = state
                self.assertEqual(self.look(3600), [self.OTHER])

    def test_a_read_that_fails_forgets_nothing_and_holds_up_no_other(self):
        self.states = {self.URL: "unreadable", self.OTHER: "MERGED"}
        with contextlib.redirect_stdout(io.StringIO()) as said:
            self.assertEqual(self.look(), [self.URL, self.OTHER])
        self.assertIn("gh failed", said.getvalue())
        self.assertEqual(self.look(), [self.URL])

    def test_a_tick_forgets_them(self):
        self.states[self.URL] = "MERGED"
        tick.tick(self.engine, {"repos": {}, "max_active": 0})
        self.assertEqual(list(self.engine.store.read("updates.json")), [self.OTHER])


class WorkItemCi(Case):
    """A delivered draft waits for green CI before it reaches you."""

    writes_notes = True

    RED = [{"name": "test", "state": "FAILURE", "link": "https://ci.test/1"}]
    GREEN = [{"name": "test", "state": "SUCCESS", "link": "https://ci.test/2"}]

    def start(self, commands=None):
        return self.engine.start("repo", "DE-1", self.root, "main", to_draft("ci"), self.source, commands=commands)

    def at_ci(self, commands=None):
        run = self.start(commands)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "build")
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        self.assertEqual((run.stands, run.current["id"], run.phase), ("working", "ci", "pushed"))
        return run

    def test_a_delivery_that_changes_check_config_still_pushes_its_draft(self):
        self.tools.behind = 1  # its ci step has a commit to push
        self.tools.edited_checks["origin/workshop/de-1"] = ["pytest.ini"]
        self.at_ci()  # which asserts it's pushed, not waiting

    def later(self, run, seconds=CI_SETTLE + 1):
        self.now += seconds
        return self.engine.advance(run)

    def red_then_fixed(self, run, says="VERDICT: RERUN\n"):
        """Red CI sends the run to build, which says `says` and changes nothing."""
        self.tools.ci = self.RED
        run = self.later(run)
        self.assertEqual(run.current["id"], "build")
        return self.finish_agent(run, run.step_agent or "ws-fd420d-de-1", "build", says)

    def at_ci_on_one_tree(self):
        self.tools.tree = "same"
        return self.at_ci()

    def reviews_started(self):
        return [a for a, _ in self.tools.prompts if "ai-review" in a]

    def test_a_ci_rerun_with_no_change_skips_the_second_review(self):
        run = self.red_then_fixed(self.at_ci_on_one_tree())
        self.assertEqual(self.reviews_started(), ["ws-fd420d-de-1-ai-review-1"])
        self.assertEqual(run.current["id"], "ci")
        skipped = [e for e in self.engine.store.events(run) if e["type"] == "review_skipped"]
        self.assertEqual([(e["step"], e["head"]) for e in skipped], [("ai-review", "one")])
        self.assertIn("PASS", (self.kept() / "ai-review.md").read_text())

    def test_a_changed_tree_runs_the_review_again(self):
        run = self.at_ci_on_one_tree()
        self.tools.tree = "other"
        run = self.red_then_fixed(run, "VERDICT: FIXED\n")
        self.assertEqual((run.current["id"], run.step_agent), ("ai-review", "ws-fd420d-de-1-ai-review-2"))

    def test_a_head_that_left_the_branch_runs_the_review_again(self):
        run = self.at_ci_on_one_tree()
        self.tools.ancestor = False
        run = self.red_then_fixed(run)
        self.assertEqual((run.current["id"], run.step_agent), ("ai-review", "ws-fd420d-de-1-ai-review-2"))

    def test_a_fix_that_needs_you_stops_the_work_item_and_a_retry_fixes_ci_again(self):
        run = self.at_ci()
        pushes, commits = self.tools.pushes, list(self.tools.commits)
        run = self.red_then_fixed(run, "VERDICT: NEEDS_YOU\n")
        self.assertEqual((run.stands, run.current["id"]), ("stop", "build"))
        self.assertEqual(run.reason, f"CI needs something only a person can do. See {self.kept() / 'build.md'}.")
        self.assertEqual((self.tools.pushes, self.tools.commits), (pushes, commits))
        self.assertEqual(self.reviews_started(), ["ws-fd420d-de-1-ai-review-1"])
        sent = set(self.kept().glob("prompt-build-*.md"))
        run = self.engine.retry(run)
        self.assertEqual((run.stands, run.current["id"]), ("working", "build"))
        again = set(self.kept().glob("prompt-build-*.md")) - sent
        self.assertEqual(len(again), 1)
        self.assertIn("CI is failing on", again.pop().read_text(encoding="utf-8"))

    def test_a_build_not_sent_back_for_ci_goes_on_whatever_its_last_line(self):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "build", "VERDICT: NEEDS_YOU\n")
        self.assertEqual((run.stands, run.current["id"]), ("working", "ai-review"))

    def at_ci_with_pr_text(self):
        env = mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": str(self.root / "none")})  # the shipped pipeline, not yours
        env.start()
        self.addCleanup(env.stop)
        self.tools.tree = "same"
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft("ci", "pr-text"), self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "build")
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        (self.kept() / "pr.md").write_text("DE-1 Move the facts\n\nWhy.\n\n## How to revert\n\nRevert the squash commit.", encoding="utf-8")
        run = self.finish_agent(run, "ws-fd420d-de-1-pr-text-1", "pr-text", "VERDICT: READY\n")
        self.assertEqual((run.stands, run.current["id"], run.phase), ("working", "ci", "pushed"))
        return run

    def test_a_ci_rerun_with_no_change_skips_both_ai_review_and_pr_text(self):
        run = self.at_ci_with_pr_text()
        text = (self.kept() / "pr.md").read_bytes()
        run = self.red_then_fixed(run)
        self.assertEqual([a for a, _ in self.tools.prompts if "ai-review" in a or "pr-text" in a], ["ws-fd420d-de-1-ai-review-1", "ws-fd420d-de-1-pr-text-1"])
        events = self.engine.store.events(run)
        self.assertEqual([(e["step"], e["head"]) for e in events if e["type"] == "review_skipped"], [("ai-review", "one"), ("pr-text", "one")])
        done = [e for e in events if e["type"] == "step" and e["step"] == "pr-text" and e["state"] == "done"]
        self.assertEqual(done[-1]["verdict"], "READY")
        self.assertEqual([e.get("peak_context") for e in done], [600, None])  # the skip ran no agent
        self.assertEqual((self.kept() / "pr.md").read_bytes(), text)
        self.assertEqual(run.current["id"], "ci")

    def test_a_changed_file_runs_both_again(self):
        run = self.at_ci_with_pr_text()
        self.tools.tree = "other"
        run = self.red_then_fixed(run, "VERDICT: FIXED\n")
        self.assertEqual((run.current["id"], run.step_agent), ("ai-review", "ws-fd420d-de-1-ai-review-2"))
        run = self.finish_agent(run, run.step_agent, "ai-review", "VERDICT: PASS\n")
        self.assertEqual((run.current["id"], run.step_agent), ("pr-text", "ws-fd420d-de-1-pr-text-2"))

    def test_a_later_verdict_that_is_not_a_pass_forgets_the_pass(self):
        for verdict in ("CHANGES_NEEDED", "NEEDS_YOU"):
            with self.subTest(verdict=verdict):
                self.setUp()  # a fresh run for each verdict
                run = self.at_ci_on_one_tree()
                self.tools.tree = "other"
                run = self.red_then_fixed(run, "VERDICT: FIXED\n")
                self.assertEqual(run.step_agent, "ws-fd420d-de-1-ai-review-2")
                run = self.finish_agent(run, run.step_agent, "ai-review", f"VERDICT: {verdict}\n")
                self.assertNotIn("ai-review", run.passed)
                if verdict == "CHANGES_NEEDED":
                    self.assertEqual(run.current["id"], "build")
                    self.tools.tree = "same"  # the very files the first PASS was on
                    run = self.finish_agent(run, run.step_agent or "ws-fd420d-de-1", "build")
                    self.assertEqual((run.current["id"], run.step_agent), ("ai-review", "ws-fd420d-de-1-ai-review-3"))

    def test_a_retry_runs_the_review_again(self):
        run = self.at_ci_on_one_tree()
        run.step, run.phase = run.index_of("ai-review"), ""
        run.stands, run.reason = "stop", "stopped"
        run = self.engine.retry(run)
        self.assertEqual((run.passed, run.current["id"], run.step_agent), ({}, "ai-review", "ws-fd420d-de-1-ai-review-2"))

    def test_a_run_on_a_pr_never_skips_a_review(self):
        run = self.at_ci_on_one_tree()
        step = run.pipeline["steps"][run.index_of("ai-review")]
        self.assertTrue(self.engine._unchanged(run, step))
        run.phase = ""
        run.replying = True
        self.assertFalse(self.engine._unchanged(run, step))

    def test_a_prompt_of_its_own_runs_the_review(self):
        run = self.at_ci_on_one_tree()
        step = run.pipeline["steps"][run.index_of("ai-review")]
        run.next_prompt = "fix-ci.md"
        self.assertFalse(self.engine._unchanged(run, step))

    def test_the_draft_is_yours_once_ci_is_green(self):
        run = self.at_ci()
        self.tools.ci = self.GREEN
        run = self.later(run)
        self.assertEqual(run.stands, "finished")
        self.assertEqual(self.tools.ci_started, [])
        self.assertIn("Draft PR ready", self.source.reports[-1])

    def test_a_work_item_its_merged_pr_closed_lands_as_merged(self):
        run = self.at_ci()
        self.source.is_closed, self.tools.behind, self.tools.ci = True, 0, self.GREEN
        self.tools.pr = {"state": "MERGED", "isDraft": False, "reviewDecision": "APPROVED", "headRefOid": "one", "baseRefName": "main", "mergeCommit": {"oid": "def"}, "body": ""}
        run.phase = ""  # ci is about to start again, as after a retry
        run = self.later(self.engine.advance(run))
        self.assertTrue(self.engine.delivered(run))  # which is what the tick lands
        run = self.engine.land(run)
        self.assertEqual((run.landed, run.deployed, self.source.moves[-1]), ("merged", "prod", "merged"))
        self.assertNotIn("dropped", [e["type"] for e in self.engine.store.events(run)])

    def test_each_check_keeps_when_it_got_to_its_state(self):
        run = self.at_ci()
        self.tools.ci = [{"name": "test", "state": "IN_PROGRESS", "link": "https://ci.test/1"}]
        run = self.later(run)
        first = self.now
        run = self.later(run, 60)
        live = json.loads((self.kept() / "ci-live.json").read_text(encoding="utf-8"))
        self.assertEqual((live["checks"][0]["since"], live["checks"][0]["link"]), (first, "https://ci.test/1"))
        self.tools.ci = self.RED
        self.later(run, 60)
        live = json.loads((self.kept() / "ci-live.json").read_text(encoding="utf-8"))
        self.assertEqual(live["checks"][0]["since"], self.now)

    def test_a_repo_whose_ci_skips_drafts_starts_it_with_its_command(self):
        self.at_ci({"ci": "az pipelines run --branch $BRANCH"})
        self.assertEqual(self.tools.ci_started, [("az pipelines run --branch $BRANCH", "workshop/de-1")])

    def test_a_ready_pr_needs_no_command_as_its_own_ci_runs(self):
        self.tools.pr = {"isDraft": False}
        self.at_ci({"ci": "az pipelines run"})
        self.assertEqual(self.tools.ci_started, [])

    def test_a_repo_with_no_checks_at_all_goes_on_after_a_wait(self):
        run = self.at_ci()
        self.assertEqual(self.later(run).current["id"], "ci")
        run = self.later(run, CI_NONE)
        self.assertEqual(run.stands, "finished")
        self.assertIn("No checks ran on the draft", (self.kept() / "ci.md").read_text(encoding="utf-8"))

    PARTLY = {"qa": "lint", "touched": {"tests/*.bats": "bats {files}"}}

    def at_partly(self):
        run = self.at_ci()
        run.commands = self.PARTLY
        return run

    def test_no_checks_stop_a_run_whose_qa_left_the_full_suite_to_ci(self):
        run = self.later(self.at_partly(), CI_NONE + 1)
        self.assertEqual(run.stands, "stop")
        self.assertIn("No checks ran on the PR, and qa ran only", run.reason)

    def test_checks_that_were_all_skipped_count_as_none(self):
        self.tools.ci = [{"name": name, "state": "SKIPPED", "link": ""} for name in ("bats", "test")]
        run = self.later(self.at_partly())
        self.assertEqual(run.stands, "working")
        run = self.later(run, CI_NONE)
        self.assertEqual(run.stands, "stop")
        self.assertIn("No checks ran on the PR", run.reason)

    def test_a_required_check_not_listed_yet_is_waited_for_where_ci_has_the_full_suite(self):
        for commands, status in ((self.PARTLY, "working"), ({}, "finished")):
            with self.subTest(commands=commands):
                self.setUp()
                run = self.at_ci()
                run.commands = commands
                self.tools.required, self.tools.ci = ["test"], [{"name": "bats", "state": "SUCCESS", "link": "https://ci.test/3"}]
                run = self.later(run)
                self.assertEqual(run.stands, status)
                if commands:
                    self.tools.ci = self.tools.ci + self.GREEN
                    self.assertEqual(self.later(run).stands, "finished")

    def test_a_required_check_that_never_starts_is_named_at_the_time_limit(self):
        run = self.at_partly()
        self.tools.required, self.tools.ci = ["test"], [{"name": "bats", "state": "SUCCESS", "link": "https://ci.test/3"}]
        run = self.later(self.later(run, 61 * 60), 31 * 60)  # it gets longer once
        self.assertEqual(run.stands, "stop")
        self.assertIn("test, which main requires, never started", run.reason)

    BATS = [{"name": "bats", "state": "SUCCESS", "link": "https://ci.test/3"}]

    def clashing(self, checks=None):
        """A run waiting at `ci` whose PR clashes with a base tip the checkout lacks."""
        run = self.at_partly()
        self.tools.required, self.tools.ci = ["test"], self.BATS if checks is None else checks
        self.tools.mergeable, self.tools.tips = "CONFLICTING", {"main": "newbase"}
        self.tools.absent = frozenset({"newbase"})
        self.tools.listed = lambda work, pattern: []  # no changed test for `touched` to run
        return run

    def resolved(self, run, verdict="FIXED"):
        self.tools.absent = frozenset() if verdict == "FIXED" else self.tools.absent
        (self.kept() / "fix-conflict.md").write_text(f"Merged.\n\nVERDICT: {verdict}\n", encoding="utf-8")
        self.tools.statuses[run.step_agent] = "idle"
        return self.engine.advance(run)

    def qa_passes(self, run):
        (self.kept() / "qa.exit").write_text("0\n", encoding="utf-8")
        return self.engine.advance(run)

    def test_a_clashing_pr_is_fixed_at_once_whatever_its_checks_say(self):
        for checks in (None, [], self.RED):
            with self.subTest(checks=checks):
                self.setUp()
                run = self.later(self.clashing(checks))
                self.assertEqual((run.stands, run.current["id"]), ("working", "fix-conflict"))
                self.assertIn("git merge refs/remotes/origin/main", self.tools.prompts[-1][1])

    def test_a_fixed_clash_is_checked_pushed_and_waits_for_ci_afresh(self):
        run = self.later(self.clashing())
        run = self.resolved(run)
        self.assertEqual(run.current["id"], "qa")
        pushes, self.tools.behind = self.tools.pushes, 1
        run = self.qa_passes(run)
        self.assertEqual((run.current["id"], run.phase, run.started_at, self.tools.pushes), ("ci", "pushed", self.now, pushes + 1))
        self.assertEqual([s["id"] for s in run.pipeline["steps"]].count("fix-conflict"), 0)
        self.assertEqual(run.base_tip, "")
        self.tools.mergeable, self.tools.ci = "MERGEABLE", self.GREEN
        self.assertEqual(self.later(run).stands, "finished")

    def test_a_fixed_clash_is_read_by_both_reviewers_before_its_checks(self):
        run = self.clashing()
        cell = profiles.build("M-medium", profiles.shipped()["M-medium"])
        run.pipeline["steps"].insert(run.index_of("ai-review") + 1, next(s for s in cell["steps"] if s["id"] == "security"))
        run.step += 1
        run.reads = {"ai-review": ["before", "PASS"], "security": ["before", "PASS"]}
        self.engine.store.save(run)
        self.tools.tree = "merged"
        self.tools.touched = lambda work, before, after: [] if before == after else ["a.py"]
        pushes, prompted = self.tools.pushes, len(self.tools.prompts)
        run = self.resolved(self.later(run))
        self.tools.behind = 1  # `ci` has the merge to push
        run = self.qa_passes(run)
        for reviewer in ("ai-review", "security"):
            self.assertEqual(run.current["id"], reviewer)
            if reviewer == "security":
                self.assertIn("- PASS: goes on to ci", (self.kept() / "where.md").read_text(encoding="utf-8"))
            run = self.finish_agent(run, run.step_agent, reviewer, "VERDICT: PASS\n")
        self.assertEqual((run.stands, run.current["id"], run.phase, self.tools.pushes - pushes, run.base_tip), ("working", "ci", "pushed", 1, ""))
        self.assertEqual(len(self.tools.prompts) - prompted, 3)  # the clash fix, then one read each
        self.assertNotIn("fix-conflict", [s["id"] for s in run.pipeline["steps"]])
        self.tools.mergeable, self.tools.ci = "MERGEABLE", self.GREEN
        self.assertEqual(self.later(run).stands, "finished")

    def test_a_ready_pr_waits_for_your_go_before_the_merge_is_pushed(self):
        run = self.resolved(self.later(self.clashing()))
        pushes, self.tools.behind, self.tools.pr = self.tools.pushes, 1, {"isDraft": False}
        run = self.qa_passes(run)
        self.assertEqual((run.stands, self.tools.pushes), ("wait", pushes))
        self.assertIn("The conflict fix is ready", run.reason)
        run = self.engine.approve(run)
        self.assertEqual((run.current["id"], run.phase, self.tools.pushes, run.base_tip), ("ci", "pushed", pushes + 1, ""))
        self.assertNotIn("fix-conflict", [s["id"] for s in run.pipeline["steps"]])

    def test_a_no_to_the_waiting_merge_goes_back_to_the_clash_not_the_builder(self):
        run = self.resolved(self.later(self.clashing()))
        self.tools.behind, self.tools.pr = 1, {"isDraft": False}
        run = self.engine.reject(self.qa_passes(run), "keep both lists")
        self.assertEqual(run.current["id"], "fix-conflict")
        self.assertIn("keep both lists", (self.kept() / "feedback.md").read_text(encoding="utf-8"))

    def test_a_failed_qa_after_the_merge_goes_back_to_the_clash(self):
        run = self.resolved(self.later(self.clashing()))
        (self.kept() / "qa.exit").write_text("1\n", encoding="utf-8")
        run = self.engine.advance(run)
        self.assertEqual((run.current["id"], run.rounds), ("fix-conflict", 1))
        sent = [e for e in self.engine.store.events(run) if e["type"] == "sent_to"]
        self.assertEqual((sent[-1]["step"], sent[-1]["sender"]), ("fix-conflict", "qa"))

    def test_work_sent_to_the_builder_drops_the_clash_fix_once_it_is_pushed(self):
        run = self.resolved(self.later(self.clashing()), "NEEDS_YOU")
        run = self.engine.retry(run, to="build")
        run.step = run.index_of("open-pr")
        run.phase, run.stands, self.tools.behind = "", "working", 1
        run = self.engine.advance(run)
        self.assertEqual((run.base_tip, run.clash_head), ("", ""))
        self.assertNotIn("fix-conflict", [s["id"] for s in run.pipeline["steps"]])

    def test_a_fix_that_is_not_safe_to_push_is_not_pushed(self):
        for absent, reason in ((frozenset({"newbase"}), "isn't merged into this branch"), (None, "rewrote the history")):
            with self.subTest(reason=reason):
                self.setUp()
                run = self.resolved(self.later(self.clashing()))
                pushes, self.tools.behind = self.tools.pushes, 1
                self.tools.absent = absent or frozenset({run.clash_head})
                run = self.qa_passes(run)
                self.assertEqual((run.stands, self.tools.pushes), ("stop", pushes))
                self.assertIn(reason, run.reason)
                if absent is None:  # merging the base again can't bring a rebased head back
                    self.assertIn(f"git merge -s ours {run.clash_head} ", run.reason)
                    self.tools.absent = frozenset()
                    run = self.engine.retry(run)
                    self.assertEqual((run.current["id"], run.phase, self.tools.pushes), ("ci", "pushed", pushes + 1))

    def test_the_merges_qa_routes_are_its_own(self):
        run = self.resolved(self.later(self.clashing()))
        told = (self.kept() / "where.md").read_text(encoding="utf-8")
        self.assertIn("- PASS: goes on to ci", told)
        self.assertIn("- FAILED: goes back to fix-conflict (0 of 2 used)", told)
        (self.kept() / "qa.exit").write_text("1\n", encoding="utf-8")
        self.engine.advance(run)
        self.assertIn("Sent back by qa, round 1 of 2.", (self.kept() / "where.md").read_text(encoding="utf-8"))

    def test_the_send_back_list_offers_qa_once_at_the_waiting_merge(self):
        run = self.resolved(self.later(self.clashing()))
        self.tools.behind, self.tools.pr = 1, {"isDraft": False}
        run = self.qa_passes(run)
        self.assertEqual((run.stands, self.engine.targets(run).count("qa")), ("wait", 1))

    def test_a_skip_the_merge_adds_to_a_test_is_sent_back(self):
        run = self.later(self.clashing())
        skip = edited("@unittest.skip('mine')")
        self.tools.test_diffs = {run.clash_head: skip, "newbase": skip}  # `origin` shows nothing where the agent pushed
        run = self.resolved(run)
        self.assertEqual((run.current["id"], run.flagged_tests), ("fix-conflict", ["tests/test_a.py: @unittest.skip('mine')"]))

    def test_the_agent_on_a_clash_is_told_not_to_push(self):
        self.later(self.clashing())
        prompt = self.tools.prompts[-1][1]
        self.assertIn("Don't push", prompt)
        self.assertNotIn("git push -u", prompt)

    def test_a_clash_for_you_stops_at_once_and_names_the_files(self):
        self.tools.clashes = ("app.py", "gone.py")
        run = self.resolved(self.later(self.clashing()), "NEEDS_YOU")
        self.assertEqual(run.stands, "stop")
        self.assertIn("A conflict needs your call: app.py, gone.py.", run.reason)
        self.assertEqual(lead.stopped(run), "")

    def test_a_clean_merge_needs_no_agent(self):
        self.tools.clashes = ()
        run = self.clashing()
        prompts = len(self.tools.prompts)
        run = self.later(run)
        self.assertEqual((run.current["id"], self.tools.merged_in, len(self.tools.prompts)), ("qa", ["newbase"], prompts))

    def test_a_run_that_keeps_clashing_stops_after_three_fixes(self):
        self.fix_clashes_until_stopped(self.clashing())

    def test_resolved_restacks_leave_the_three_clash_fixes_at_ci(self):
        run = self.clashing()
        clashing = (self.tools.tips, self.tools.absent)
        for n in range(RESTACKS):
            stacked_on_a_conflict(self, run)
            self.tools.tips, self.tools.absent = {"workshop/de-0": f"below{n}"}, frozenset()
            run = self.engine.advance(self.engine.restack(self.engine.store.load("repo", "DE-1")))
            self.tools.conflict, self.tools.ancestor = False, True
            run = self.finish_agent(run, run.step_agent, "restack", "VERDICT: DONE\n")
        self.assertEqual(run.clashes, RESTACKS)
        run.below, run.base, (self.tools.tips, self.tools.absent) = "", "main", clashing
        run = self.engine.advance(run)  # `ci` pushes, and waits
        self.assertEqual((run.current["id"], run.phase), ("ci", "pushed"))
        self.fix_clashes_until_stopped(run)

    def fix_clashes_until_stopped(self, run):
        for tip in range(RESTACKS):
            self.tools.tips, self.tools.absent = {"main": f"tip{tip}"}, frozenset({f"tip{tip}"})
            run = self.resolved(self.later(run))
            self.tools.behind = 1
            run = self.qa_passes(run)
        self.tools.tips, self.tools.absent = {"main": "last"}, frozenset({"last"})
        run = self.later(run)
        self.assertEqual(run.stands, "stop")
        self.assertIn("in a.py, after 3 fixes", run.reason)

    def test_a_pr_that_starts_to_clash_in_the_extra_time_is_still_fixed(self):
        run = self.clashing()
        self.tools.mergeable = "UNKNOWN"
        run = self.later(run, 61 * 60)
        self.assertEqual((run.stands, run.current["id"]), ("working", "ci"))
        self.tools.mergeable = "CONFLICTING"
        self.assertEqual(self.later(run, 60).current["id"], "fix-conflict")

    def test_an_unknown_or_stale_clash_waits_as_before(self):
        for mergeable, absent in (("UNKNOWN", {"newbase"}), ("CONFLICTING", set())):
            with self.subTest(mergeable=mergeable):
                self.setUp()
                run = self.clashing()
                self.tools.mergeable, self.tools.absent = mergeable, frozenset(absent)
                run = self.later(self.later(run, 61 * 60), 31 * 60)
                self.assertEqual(run.stands, "stop")
                self.assertIn("never started", run.reason)
                self.assertNotIn("fix-conflict", [s["id"] for s in run.pipeline["steps"]])

    def test_a_stacked_run_leaves_the_clash_to_restack(self):
        run = self.clashing([])
        run.below, run.below_head = "DE-0", "newbase"
        self.engine.save(run)
        run = self.later(run, CI_NONE + 1)
        self.assertEqual((run.stands, run.current["id"]), ("working", "ci"))
        run = self.later(run, 61 * 60)
        self.assertEqual(run.stands, "stop")
        self.assertIn("A conflict needs your call", run.reason)

    def test_required_checks_that_cannot_be_read_do_not_hold_a_green_pr(self):
        run = self.at_partly()
        self.tools.required_checks = mock.Mock(side_effect=ToolError("no access"))
        self.tools.ci = self.GREEN
        self.assertEqual(self.later(run).stands, "finished")

    def test_red_goes_back_to_the_builder_then_stops_naming_the_checks(self):
        run = self.at_ci()
        self.tools.ci = self.RED
        for attempt in (2, 3):
            run = self.later(run)
            self.assertEqual(run.current["id"], "build")
            self.assertIn("CI is failing on", self.tools.prompts[-1][1])
            run = self.finish_agent(run, run.step_agent, "build")
            run = self.finish_agent(run, f"ws-fd420d-de-1-ai-review-{attempt}", "ai-review", "VERDICT: PASS\n")
        run = self.later(run)
        self.assertEqual(run.stands, "stop")
        self.assertIn("ci still says FAILED after 2 rounds", run.reason)
        self.assertIn("- test: FAILURE https://ci.test/1", (self.kept() / "ci.md").read_text(encoding="utf-8"))

class WorkItemCopilot(Case):
    """Copilot reviews the draft, and its threads are answered before it reaches you."""

    THREAD = {"id": "T1", "comment": 11, "path": "a.py", "line": 3, "body": "This drops the last row."}

    def at_copilot(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft("copilot"), self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "build")
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        self.assertEqual((run.current["id"], run.phase, self.tools.copilot_asked), ("copilot", "asked", 1))
        return run

    def reviewed(self, run, *threads):
        self.tools.copilot_reviewed, self.tools.copilot_threads = True, list(threads)
        return self.engine.advance(run)

    def test_a_review_with_no_threads_hands_you_the_draft(self):
        run = self.engine.advance(self.at_copilot())
        self.assertEqual(run.current["id"], "copilot")  # still waiting for Copilot
        run = self.reviewed(run)
        self.assertEqual(run.stands, "finished")

    def test_threads_go_to_the_builder_then_each_is_answered_and_resolved(self):
        run = self.reviewed(self.at_copilot(), self.THREAD)
        self.assertEqual(run.current["id"], "build")
        self.assertIn("Copilot reviewed the draft PR", self.tools.prompts[-1][1])
        self.assertIn("This drops the last row.", (self.kept() / "copilot.md").read_text(encoding="utf-8"))
        (self.kept() / "copilot-replies.json").write_text(json.dumps([{"thread": "T1", "reply": "Fixed: the loop keeps the last row."}]))
        run = self.finish_agent(run, run.step_agent, "build")
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-2", "ai-review", "VERDICT: PASS\n")
        self.assertEqual(run.stands, "finished")
        self.assertEqual(self.tools.answered_threads, {"T1": (11, "[ai] Fixed: the loop keeps the last row.")})
        self.assertEqual(self.tools.copilot_asked, 1)

    def test_a_second_copilot_report_keeps_the_first(self):
        run = self.at_copilot()
        (self.kept() / "copilot.md").write_text("an earlier review\n")
        self.reviewed(run)
        self.assertEqual((self.kept() / "copilot-1.md").read_text(), "an earlier review\n")

    def test_a_thread_left_without_a_reply_stops_the_run(self):
        run = self.reviewed(self.at_copilot(), self.THREAD)
        (self.kept() / "copilot-replies.json").write_text("[]")
        run = self.finish_agent(run, run.step_agent, "build")
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-2", "ai-review", "VERDICT: PASS\n")
        self.assertEqual(run.stands, "stop")
        self.assertIn("`a.py:3`", run.reason)
        self.assertTrue((self.kept() / "copilot-replies-posted.json").exists())

    def test_a_repo_without_copilot_stops_at_once(self):
        self.tools.copilot_on = False
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft("copilot"), self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "build")
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        self.assertEqual(run.stands, "stop")
        self.assertIn("Copilot isn't on for this repo", run.reason)

    def test_no_review_in_time_stops_the_run(self):
        run = self.at_copilot()
        self.now += 21 * 60
        run = self.engine.advance(run)
        self.now += 10 * 60
        run = self.engine.advance(run)
        self.now += 21 * 60
        run = self.engine.advance(run)
        self.assertEqual(run.stands, "stop")
        self.assertIn("Copilot hasn't reviewed the draft after 20 minutes", run.reason)

class RulePatterns(unittest.TestCase):
    def test_each_rule_takes_its_own_stop_and_no_other(self):
        gh = "ci failed: gh pr failed: "
        taken = {
            "Agent ws-fd420d-de-1 has gone, so tasks didn't finish.": rules.GONE,
            "ai-review ran past its time limit. Look at agent ws-fd420d-de-1-ai-review-1.": rules.TIME,
            "qa ran past its time limit. See /runs/qa.md.": rules.TIME,
            "Copilot hasn't reviewed the draft after 20 minutes. Retry asks it again.": rules.COPILOT,
            "CI hasn't finished after 60 minutes.": rules.CI,
            gh + "HTTP 502: 502 Bad Gateway (https://api.github.com/graphql)": rules.GITHUB,
            "open-pr failed: gh pr failed: something\nHTTP 504: Gateway Timeout": rules.GITHUB,
            "copilot failed: gh api failed: HTTP 503": rules.GITHUB,
            gh + "dial tcp 1.2.3.4:443: connect: connection timed out": rules.GITHUB,
            gh + "read: connection reset by peer": rules.GITHUB,
            gh + "dial tcp: i/o timeout": rules.GITHUB,
            gh + "net/http: TLS handshake timeout": rules.GITHUB,
            "Agent ws-fd420d-de-1 showed nothing new for 20 minutes, with no new commit, while herdr said it was working. Its pane: x": rules.QUIET,
            "tasks finished without writing tasks.md, as its last turn ended on a passing API error: Request timed out.": rules.API,
            "qa process died without an exit code. See /runs/qa.md.": rules.DIED,
            "tasks finished without writing tasks.md.": rules.MISSING,
        }
        for reason, rule in taken.items():
            self.assertEqual(rules.match(reason, "report" if rule in (rules.API, rules.MISSING) else "broken"), rule, reason)
        left = (
            "qa ran past its time limit and changed files, which would land in the PR. See qa.md.",
            "qa ran past its time limit, and workshop couldn't check whether it changed files, which would land in the PR. See qa.md.",
            "Agent ws-fd420d-de-1 is waiting for an answer in its pane: qa ran past its time limit. Agent x has gone, so",
            "Agent ws-fd420d-de-1 is waiting for an answer in its pane: Agent x showed nothing new for 20 minutes",
            "ai-review passed its deadline of 90 minutes, twice its time limit. It had said working for 90 minutes.",
            "No checks ran on the fix.",
            "Copilot left 2 threads. See copilot.md.",
            "GitHub didn't request a Copilot review, so Copilot isn't on for this repo.",
            "ci still says FAILED after 2 rounds. See ci.md.",
            "CI still fails. See ci.md.",
            "login: preflight didn't finish in 2 minutes, so qa didn't run. See qa.md.",
            gh + "HTTP 401: Bad credentials",
            gh + "HTTP 422: Validation Failed",
            "ci failed: git push failed: connection reset by peer",
            "The PR's head is abc1234, not the fix workshop pushed, so someone else has pushed. Look before going on.",
            "build committed what looks like a secret: .env",
            "qa process died without an exit code and changed files, which would land in the PR. See qa.md.",
            "qa process died without an exit code, and workshop couldn't check whether it changed files, which would land in the PR. See qa.md.",
            "build process died without an exit code. See build.md.",
            "preflight process died without an exit code, so qa never ran. See qa.md.",
            "tasks gave no valid verdict.",
            "tasks finished without writing tasks.md, as its last turn ended on an API error: Failed to authenticate. API Error: 401",
            "tasks asks: it finished without writing tasks.md, as its last turn ended on a passing API error: x",
        )
        for reason in left:
            self.assertEqual([rules.match(reason, code) for code in ("broken", "report")], [None, None], reason)

class RetryRules(Case):
    def ruled(self):
        return [e for e in self.engine.store.history() if e["type"] == "rule_retried"]

    def heard(self):
        return len(self.tools.notes), len(self.source.reports), self.source.moves.count("blocked")

    def taken(self, run, rule, before):
        self.assertEqual((run.stands, run.reason, self.heard()), ("working", "", before))
        self.assertEqual([e["rule"] for e in self.ruled()], [rule.name])

    def stops_with(self, run, words):
        self.assertEqual(run.stands, "stop")
        self.assertIn(words, run.reason)
        self.assertEqual((self.tools.notes[-1], self.source.moves[-1], lead.stopped(run)), ("Workshop: DE-1 needs you", "blocked", run.reason))

    def later(self, run, seconds):
        self.now += seconds
        return self.engine.advance(run)

    def gone(self, run):
        self.tools.statuses[run.step_agent or run.agent] = "gone"
        return self.engine.advance(run)

    def waits(self, busy):
        """The waits between starts, with herdr refusing the first `busy` of them."""
        waited = []
        self.engine.wait, self.tools.busy = waited.append, busy
        return waited

    def test_a_busy_pane_is_tried_again(self):
        waited = self.waits(1)
        run = self.start()
        self.assertEqual((run.stands, run.phase, self.tools.started, waited), ("working", "prompted", ["ws-fd420d-de-1"], [5]))
        self.assertEqual((self.tools.notes, self.source.moves.count("blocked")), ([], 0))
        [retried] = self.ruled()
        self.assertEqual((retried["rule"], retried["step"], retried["until"]), (rules.BUSY, "tasks", self.now + 5))
        self.assertIn("agent_pane_busy", retried["reason"])

    def test_a_pane_busy_on_every_try_stops_with_herdrs_words(self):
        waited = self.waits(3)
        self.stops_with(self.start(), "agent_pane_busy")
        self.assertEqual((waited, [e["rule"] for e in self.ruled()], self.tools.started), ([5, 10], [rules.BUSY] * 2, []))

    def test_another_start_error_is_not_tried_again(self):
        waited, self.tools.start_fails = self.waits(0), True
        self.stops_with(self.start(), "agent_pane_not_found")
        self.assertEqual((waited, self.ruled()), ([], []))

    def test_a_gone_agent_starts_again_at_once_then_stops(self):
        run, before = self.start(), self.heard()
        self.tools.lost = {run.pane}
        run = self.gone(run)
        self.taken(run, rules.GONE, before)
        self.assertEqual((run.phase, self.tools.started, run.pane), ("prompted", ["ws-fd420d-de-1", "ws-fd420d-de-1"], "p1"))
        self.stops_with(self.gone(run), "has gone")
        self.assertEqual(len(self.ruled()), 1)

    def test_the_first_goes_spend_still_counts(self):
        self.gone(self.start())
        self.assertEqual([e["step"] for e in self.engine.store.history() if e["type"] == "spent"], ["tasks"])

    def test_neither_your_retry_nor_the_lead_agents_gives_a_rule_another_go(self):
        for person in (True, False):
            with self.subTest(person=person):
                self.setUp()
                run = self.engine.retry(self.park_gone(self.start()), person=person)
                self.stops_with(self.gone(run), "has gone")

    def test_each_step_gets_its_own_go(self):
        run = self.finish_agent(self.gone(self.start()), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual(self.gone(run).stands, "working")

    LOST = "API Error: Connection lost mid-response. The response above may be incomplete."

    def ends_turn(self, run):
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        return self.engine.advance(run)

    def test_a_step_a_dropped_connection_ended_runs_again_after_a_minute(self):
        run, before = self.start(), self.heard()
        self.tools.api_failed = (self.LOST, True)
        run = self.ends_turn(run)
        self.assertEqual((run.stands, run.reason, self.heard()), ("working", "", before))
        self.assertEqual([(e["rule"], e["until"]) for e in self.ruled()], [("API error", self.now + 60)])
        self.assertEqual(len(self.tools.prompts), 1)
        run = self.later(run, 60)
        self.assertEqual((run.phase, len(self.tools.prompts)), ("prompted", 2))
        self.tools.api_failed = ("", False)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual(run.current["id"], "build")
        self.assertEqual([e["step"] for e in self.engine.store.history() if e["type"] == "spent"], ["tasks", "tasks"])

    def test_a_second_passing_api_error_stops_with_it(self):
        self.tools.api_failed = ("API Error: Repeated 529 Overloaded errors", True)
        run = self.later(self.ends_turn(self.start()), 60)
        self.stops_with(self.ends_turn(run), "API error: API Error: Repeated 529 Overloaded errors")
        self.assertEqual(len(self.ruled()), 1)

    def test_a_fresh_steps_agent_is_replaced_after_an_api_error(self):
        run = self.to_verify()
        closed = len(self.tools.closed)
        self.tools.api_failed = (self.LOST, True)
        run = self.later(self.ends_turn(run), 60)
        self.assertEqual((run.stands, run.phase, run.step_agent, len(self.tools.closed)), ("working", "prompted", "ws-fd420d-de-1-ai-review-2", closed + 1))
        self.assertEqual([e["rule"] for e in self.ruled()], ["API error"])

    def test_a_usage_limit_is_not_retried(self):
        folder = self.root / "transcripts"
        folder.mkdir()
        refused = {"type": "assistant", "timestamp": datetime.fromtimestamp(self.now + 5, UTC).isoformat(), "message": {"content": [{"type": "text", "text": "You've hit your limit."}]}, "error": "rate_limit", "isApiErrorMessage": True, "apiError": "usage_limit_reached", "apiErrorStatus": 429, "apiErrorParams": {"rate_limit_info": {"rateLimitType": "overage", "resetsAt": self.now + 3600}}}
        (folder / "s.jsonl").write_text(json.dumps(refused), encoding="utf-8")
        self.tools.cut_off = transcripts.cut_off  # the real reads, over that transcript
        self.tools.api_error = transcripts.api_error
        with mock.patch("workshop.transcripts.transcripts", lambda work: folder):
            self.stops_with(self.ends_turn(self.start()), "ended on an API error: You've hit your limit.")
        self.assertEqual(self.ruled(), [])

    def test_a_missing_report_with_no_api_error_stops_the_second_time(self):
        run = self.ends_turn(self.ends_turn(self.start()))
        self.assertEqual((run.stands, run.reason, [e["rule"] for e in self.ruled()]), ("stop", "tasks finished without writing tasks.md.", ["no report"]))

    def test_a_talks_gone_agent_is_yours(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", {"name": "x", "steps": [{"id": "talk", "kind": "agent", "prompt": "tasks.md", "interactive": True, "verdict": ["DONE"]}]}, self.source)
        self.assertEqual((self.gone(run).stands, self.ruled()), ("stop", []))

    def test_a_rule_that_fails_stops_with_the_stops_own_words(self):
        run = self.start()
        self.tools.pane_alive = mock.Mock(side_effect=ToolError("herdr pane failed"))
        run = self.gone(run)
        self.stops_with(run, "has gone")
        self.assertEqual((run.ruled, self.ruled()), ({}, []))

    def reviewing(self):
        run = self.finish_agent(self.to_verify(), "ws-fd420d-de-1", "unused")
        self.assertEqual((run.current["id"], run.step_agent), ("ai-review", "ws-fd420d-de-1-ai-review-1"))
        return run

    def test_a_fresh_agent_past_its_time_is_replaced_once(self):
        run = self.to_verify()
        before, closed = self.heard(), len(self.tools.closed)
        run = self.later(run, STEP_TIMEOUT + 1)
        self.taken(run, rules.TIME, before)
        self.assertEqual((run.phase, run.step_agent, len(self.tools.closed)), ("prompted", "ws-fd420d-de-1-ai-review-2", closed + 1))
        self.stops_with(self.later(run, STEP_TIMEOUT + 1), "time limit")

    def test_an_agent_past_its_time_that_may_have_work_to_lose_stops_first_time(self):
        self.stops_with(self.later(self.start(), STEP_TIMEOUT + 1), "time limit")  # the run's own agent
        self.setUp()
        run = self.to_verify()
        (self.kept() / "ai-review.md").write_text("Done.", encoding="utf-8")
        self.stops_with(self.later(run, STEP_TIMEOUT + 1), "time limit")
        self.assertEqual(self.ruled(), [])

    def test_a_restarted_step_keeps_the_findings_it_was_sent_back_with(self):
        for how in ("gone", "past its time limit", "cut off by an API error"):
            with self.subTest(how):
                self.setUp()
                run = self.finish_agent(self.reviewing(), "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: CHANGES_NEEDED\n")
                first = self.tools.prompts[-1][1]
                if how == "cut off by an API error":
                    self.tools.api_failed = (self.LOST, True)
                    run = self.later(self.ends_turn(run), 60)
                else:
                    run = self.gone(run) if how == "gone" else self.later(run, STEP_TIMEOUT + 1)
                agent, again = self.tools.prompts[-1]
                self.assertEqual((run.stands, agent, len(self.ruled())), ("working", "ws-fd420d-de-1-build-3", 1))
                if how == "past its time limit":  # told of that too, and nothing else
                    again, _, added = again.rpartition("\n\nThe last agent on this step ran out of time.")
                    self.assertEqual(added.strip(), "Its commits and edits are in the worktree. Keep them, commit what is there and finish in small steps.")
                self.assertEqual(again.replace("build-3.md`", "build-2.md`").strip(), first.strip())  # only the prompt's own name moves on
                for words in (str(self.kept() / "ai-review.md"), str(self.kept() / "build-1.md")):
                    self.assertIn(words, again)

    def test_a_restarted_step_starts_from_what_its_gone_agent_wrote(self):
        run = self.finish_agent(self.reviewing(), "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: CHANGES_NEEDED\n")
        (self.kept() / "build.md").write_text("Half done.", encoding="utf-8")
        self.gone(run)
        self.assertIn(str(self.kept() / "build-2.md"), self.tools.prompts[-1][1])
        self.assertEqual((self.kept() / "build-2.md").read_text(encoding="utf-8"), "Half done.")

    def test_a_rule_that_fails_partway_leaves_the_earlier_report_aside(self):
        run = self.finish_agent(self.reviewing(), "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: CHANGES_NEEDED\n")
        run = self.finish_agent(run, run.step_agent, "build")
        self.assertEqual(run.step_agent, "ws-fd420d-de-1-ai-review-2")
        self.tools.lost = {run.pane}
        self.tools.linked = mock.Mock(side_effect=ToolError("herdr worktree failed"))
        self.stops_with(self.gone(run), "has gone")
        self.assertFalse((self.kept() / "ai-review.md").exists())
        self.assertTrue((self.kept() / "ai-review-1.md").exists())

    def test_an_agent_with_a_question_for_you_is_never_replaced(self):
        for how in ("gone", "past its time limit"):
            with self.subTest(how):
                self.setUp()
                run = self.reviewing()
                (self.kept() / "ask.md").write_text("Ask: Which one?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
                if how == "gone":
                    run = self.gone(run)
                else:
                    self.tools.statuses[run.step_agent] = "working"
                    run = self.later(run, STEP_TIMEOUT + 1)
                self.stops_with(run, "has gone" if how == "gone" else "time limit")
                self.assertEqual(self.ruled(), [])

    def test_only_qa_among_commands_runs_again_after_its_time_limit(self):
        pipeline = {"name": "x", "steps": [{"id": "migrate", "kind": "command"}]}
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source, commands={"migrate": "./migrate"})
        self.stops_with(self.later(run, STEP_TIMEOUT + 1), "time limit")
        self.assertEqual((self.ruled(), self.tools.commands), ([], ["./migrate"]))

    def test_a_fix_rounds_ci_doesnt_inherit_the_longer_watch(self):
        pipeline = to_draft("ci")
        next(s for s in pipeline["steps"] if s["id"] == "ci")["minutes"] = 10
        pending, red = [{"name": "test", "state": "QUEUED", "link": ""}], [{"name": "test", "state": "FAILURE", "link": ""}]
        self.tools.ci = pending
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "build")
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        run = self.later(run, 11 * 60)
        self.tools.ci = red
        run = self.later(run, 60)
        self.assertEqual(run.current["id"], "build")
        self.tools.ci = pending
        run = self.finish_agent(run, run.step_agent, "build")
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-2", "ai-review", "VERDICT: PASS\n")
        self.assertEqual((run.current["id"], run.phase), ("ci", "pushed"))
        self.stops_with(self.later(run, 11 * 60), "CI hasn't finished after 10 minutes")

    def at(self, step):
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft(step), self.source, commands={"ci": "start"})
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "build")
        return self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")

    def test_copilot_is_asked_again_after_ten_minutes_once(self):
        run, before = self.at("copilot"), self.heard()
        run = self.later(run, 21 * 60)
        self.taken(run, rules.COPILOT, before)
        self.assertEqual(self.ruled()[0]["until"], self.now + 600)
        run = self.later(run, 599)
        self.assertEqual(self.tools.copilot_asked, 1)
        run = self.later(run, 1)
        self.assertEqual((self.tools.copilot_asked, run.phase), (2, "asked"))
        self.stops_with(self.later(run, 21 * 60), "Copilot hasn't reviewed")

    def test_pending_ci_is_watched_for_longer_and_nothing_starts_again(self):
        self.tools.ci = [{"name": "test", "state": "QUEUED", "link": ""}]
        run = self.at("ci")
        before, done = self.heard(), (self.tools.pushes, len(self.tools.ci_started))
        run = self.later(run, 61 * 60)
        self.taken(run, rules.CI, before)
        run = self.later(run, 29 * 60)
        self.assertEqual((run.stands, run.phase, (self.tools.pushes, len(self.tools.ci_started))), ("working", "pushed", done))
        self.stops_with(self.later(run, 2 * 60), "CI hasn't finished after 91 minutes")

    def test_a_check_that_passes_in_the_longer_watch_goes_on(self):
        self.tools.ci = [{"name": "test", "state": "QUEUED", "link": ""}]
        run = self.later(self.at("ci"), 61 * 60)
        self.tools.ci = [{"name": "test", "state": "SUCCESS", "link": ""}]
        self.assertEqual(self.later(run, 60).stands, "finished")

    def test_a_github_error_opening_the_pr_is_tried_again_after_five_minutes_once(self):
        down = ToolError("gh pr failed: HTTP 502: Bad Gateway")
        self.tools.find_pr = mock.Mock(side_effect=[down, down])
        run = self.to_verify()
        before = self.heard()
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        self.taken(run, rules.GITHUB, before)
        run = self.later(run, 299)
        self.assertEqual(self.tools.find_pr.call_count, 1)
        self.stops_with(self.later(run, 1), "open-pr failed: gh pr failed: HTTP 502")

    def test_a_github_error_keeps_where_ci_and_copilot_had_got_to(self):
        for step, call, phase in (("ci", "checks", "pushed"), ("copilot", "copilot", "asked")):
            with self.subTest(step):
                self.setUp()
                run = self.at(step)
                setattr(self.tools, call, mock.Mock(side_effect=ToolError("gh pr failed: HTTP 503")))
                run = self.later(run, CI_SETTLE + 1)
                self.assertEqual((run.stands, run.phase, run.wake_at, self.tools.copilot_asked), ("working", phase, self.now + 300, int(step == "copilot")))

    def test_a_github_error_where_a_second_go_could_repeat_or_drop_something_stops(self):
        down = ToolError("gh api failed: HTTP 502")
        run = self.at("copilot")
        self.tools.copilot_threads, self.tools.copilot_reviewed = [WorkItemCopilot.THREAD], True
        run = self.engine.advance(run)
        (self.kept() / "copilot-replies.json").write_text(json.dumps([{"thread": "T1", "reply": "Fixed."}]))
        self.tools.answer_thread = mock.Mock(side_effect=down)
        run = self.finish_agent(run, run.step_agent, "build")
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-2", "ai-review", "VERDICT: PASS\n")
        self.stops_with(run, "copilot failed: gh api failed")
        self.setUp()
        self.tools.spent = mock.Mock(side_effect=ToolError("gh api failed: HTTP 502"))  # any call from an agent step
        self.stops_with(self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n"), "tasks failed: gh api")

    QUIET = 20 * 60 + 1

    def frozen(self, run, text="✻ Thinking… (32m 10s)"):
        """A turn stopped mid-tool, as after a dropped connection: herdr still reads working, and the pane holds still."""
        self.tools.panes[run.step_pane or run.pane] = text
        return self.engine.advance(run)

    def test_a_static_pane_with_no_commits_is_told_to_carry_on_once_then_stops(self):
        run, before = self.frozen(self.start()), self.heard()
        run = self.later(run, self.QUIET)
        self.taken(run, rules.QUIET, before)
        self.assertEqual((run.phase, self.tools.started, [n[:2] for n in self.tools.nudges]), ("prompted", ["ws-fd420d-de-1"], [("ws-fd420d-de-1", run.pane)]))
        run = self.later(run, self.QUIET)
        self.stops_with(run, "Agent ws-fd420d-de-1 showed nothing new for 20 minutes")
        self.assertIn("Look in its pane", run.reason)
        self.assertNotIn("Thinking", run.reason)
        self.assertEqual(len(self.tools.nudges), 1)

    def test_a_quiet_pane_that_still_moves_is_left_alone(self):
        run = self.frozen(self.start(), "(1s)")
        for second in range(2, 5):
            self.tools.panes[run.pane] = f"({second}s)"
            run = self.later(run, 10 * 60)
        self.assertEqual((run.stands, self.tools.nudges, self.ruled()), ("working", [], []))

    def test_a_new_commit_counts_as_moving(self):
        run = self.frozen(self.start())
        self.tools.heads = ["two"]
        run = self.later(run, self.QUIET)
        self.assertEqual((run.stands, self.tools.nudges), ("working", []))

    def test_a_pane_that_cant_be_read_is_no_evidence(self):
        run = self.later(self.later(self.start(), self.QUIET), self.QUIET)
        self.assertEqual((run.stands, self.tools.nudges), ("working", []))

    def test_an_agent_waiting_on_its_own_background_work_isnt_quiet(self):
        run = self.frozen(self.start())
        self.tools.statuses["ws-fd420d-de-1"], self.tools.pending = "idle", {"task"}
        run = self.later(run, self.QUIET)
        self.assertEqual((run.stands, self.tools.nudges), ("working", []))

    def test_a_talk_that_freezes_is_told_to_carry_on(self):
        talk = {"name": "x", "steps": [{"id": "talk", "kind": "agent", "prompt": "tasks.md", "interactive": True, "verdict": ["DONE"]}]}
        run = self.frozen(self.engine.start("repo", "DE-1", self.root, "main", talk, self.source))
        run = self.later(run, self.QUIET)
        self.assertEqual((run.stands, [n[0] for n in self.tools.nudges]), ("working", ["ws-fd420d-de-1"]))
        self.assertNotIn("report", self.tools.nudges[0][2])  # in a talk, the report ends it, which needs your yes

    def test_quiet_minutes_comes_from_the_config(self):
        self.engine.quiet_minutes = 5
        run = self.later(self.frozen(self.start()), 5 * 60 + 1)
        self.assertEqual(len(self.tools.nudges), 1)

    PROMPT = 10 * 60 + 1

    def test_a_pane_at_a_prompt_stops_after_prompt_minutes(self):
        run = self.start()
        self.tools.statuses["ws-fd420d-de-1"], self.tools.screens[run.pane] = "blocked", "Allow edit? | 1. Yes 2. No"
        self.assertEqual(self.later(run, 0).stands, "working")
        run = self.later(run, self.PROMPT)
        self.assertEqual((run.stands, run.reason), ("stop", "Agent ws-fd420d-de-1 is waiting for an answer in its pane. It had said blocked for 10 minutes. Look in its pane for what it asks."))

    def test_a_blocked_pane_that_still_moves_isnt_at_a_prompt(self):
        run = self.start()
        self.tools.statuses["ws-fd420d-de-1"] = "blocked"
        for second in range(4):
            self.tools.panes[run.pane] = f"({second}s)"
            run = self.later(run, 5 * 60)
        self.assertEqual(run.stands, "working")

    def test_prompt_minutes_comes_from_the_config(self):
        self.engine.prompt_minutes = 2
        run = self.start()
        self.tools.statuses["ws-fd420d-de-1"] = "blocked"
        self.assertEqual(self.later(self.later(run, 0), 2 * 60 + 1).stands, "stop")

    def test_unknown_is_never_done(self):
        run = self.start()
        self.tools.statuses["ws-fd420d-de-1"] = "unknown"
        self.assertEqual((self.later(run, 60).stands, run.current["id"]), ("working", "tasks"))
        (self.kept() / "tasks.md").write_text("## Decision\n\nAsk: B?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n\nVERDICT: READY\n", encoding="utf-8")
        self.assertEqual(self.later(run, 60).current["id"], "build")

    def test_unknown_with_a_question_asks_it(self):
        run = self.start()
        self.tools.statuses["ws-fd420d-de-1"] = "unknown"
        (self.kept() / "ask.md").write_text("Ask: Which one?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        self.assertEqual(self.later(run, 60).stands, "wait")

    def test_a_wedged_step_stops_at_its_deadline_and_quotes_no_pane(self):
        run = self.start()
        self.tools.statuses["ws-fd420d-de-1"], self.tools.panes[run.pane] = "unknown", "line one\n\n⎿  Running tests…"
        run = self.later(run, 60)
        run = self.later(run, 2 * STEP_TIMEOUT)
        self.stops_with(run, "tasks passed its deadline of 90 minutes, twice its time limit.")
        self.assertIn("It had said unknown for 90 minutes. Look in its pane", run.reason)
        self.assertNotIn("line one", run.reason)
        self.assertIsNone(rules.match(run.reason, run.reason_code))

    def test_the_deadline_outlasts_a_rule_restart_but_not_your_retry(self):
        run = self.to_verify()
        run = self.later(run, STEP_TIMEOUT + 1)  # the time limit rule starts a fresh reviewer
        self.tools.statuses[run.step_agent] = "unknown"
        run = self.later(run, STEP_TIMEOUT)
        self.stops_with(run, "passed its deadline")
        run = self.engine.retry(run, person=True)
        self.tools.statuses[run.step_agent] = "unknown"
        self.assertEqual(self.later(run, STEP_TIMEOUT).stands, "working")

    def test_a_usage_limit_wait_doesnt_count_towards_the_deadline(self):
        run = self.start()
        self.tools.statuses["ws-fd420d-de-1"], self.tools.resets = "idle", self.now + 3 * STEP_TIMEOUT
        run = self.later(run, 60)
        self.assertTrue(run.resumes_at)
        run = self.later(run, run.resumes_at - self.now + 1)
        self.tools.statuses["ws-fd420d-de-1"] = "unknown"
        self.assertEqual(self.later(run, STEP_TIMEOUT).stands, "working")

class BlockedAtTrust(RetryRules):
    EDIT = "Yes, I trust this folder. | " + "+    value = clean(value) | " * 15 + "Allow edit? | 1. Yes 2. No"
    SHORT = ("Read the untrusted input. | Allow edit? | 1. Yes 2. No", "Edit test_trust_blocked_note.py | Allow edit? | 1. Yes 2. No")
    NOT_READY = 'herdr agent failed: {"error":{"code":"agent_not_ready","message":"agent claude in pane p1 blocked during startup"},"id":"cli:agent:start"}'

    def blocked(self, screen="Is this a project you trust? 1. Yes, I trust this folder"):
        self.tools.blocked_start, self.tools.screens["p1"] = self.NOT_READY, screen
        return self.start()

    def fixed(self):
        """The person trusted the folder, so the start works now."""
        self.tools.blocked_start = ""

    def test_the_trust_prompt_stops_in_words_naming_it_and_the_checkout(self):
        run = self.blocked()
        self.assertEqual((run.stands, self.source.moves[-1]), ("stop", "blocked"))
        self.assertIn("trust prompt", run.reason)
        self.assertIn(run.repo_path, run.reason)
        self.assertNotIn("agent_not_ready", run.reason)
        self.assertNotIn('{"error"', run.reason)

    def test_another_screen_is_not_called_the_trust_prompt(self):
        run = self.blocked("Select a model | 1. Sonnet")
        self.stops_with(run, "agent_not_ready")
        self.assertNotIn("trust prompt", run.reason)

    def test_trust_far_above_an_edit_prompt_is_not_the_trust_prompt(self):
        run = self.blocked(self.EDIT)
        self.stops_with(run, "agent_not_ready")
        self.assertNotIn("trust prompt", run.reason)

    def test_a_short_edit_prompt_holding_the_word_trust_is_not_the_trust_prompt(self):
        for screen in self.SHORT:
            with self.subTest(screen=screen):
                self.setUp()
                run = self.blocked(screen)
                self.stops_with(run, "agent_not_ready")
                self.assertNotIn("trust prompt", run.reason)

    def test_a_long_trust_prompt_is_still_seen_and_replaced(self):
        run = self.blocked("Accessing workspace: | " + "Claude Code can read, edit and run files here. | " * 8 + "1. Yes, I trust this folder | 2. No, exit")
        self.assertIn("trust prompt", run.reason)
        self.fixed()
        run = self.engine.retry(run)
        self.assertEqual((self.tools.closed, run.stands, run.pane), (["p1"], "working", "p2"))

    def test_the_lead_agent_leaves_it_to_the_person(self):
        run = self.blocked()
        self.assertEqual(lead.stopped(run), "")

    def test_a_retry_closes_the_blocked_pane_before_the_new_agent_starts(self):
        run = self.blocked()
        self.fixed()
        self.tools.closed.clear()
        starts = []
        start = self.tools.start_agent
        self.tools.start_agent = lambda *a, **k: (starts.append(list(self.tools.closed)), start(*a, **k))[1]
        run = self.engine.retry(run)
        self.assertEqual((starts, run.stands, run.step, self.tools.closed), ([["p1"]], "working", 0, ["p1"]))
        self.assertEqual((self.tools.started, run.phase, run.pane), ([run.agent], "prompted", "p2"))

    def test_a_retry_replaces_a_pane_herdr_reports_at_work_while_blocked_at_the_trust_prompt(self):
        run = self.blocked()
        self.fixed()
        self.tools.at_work.add(run.pane)
        run = self.engine.retry(run)
        self.assertEqual((run.stands, run.pane, self.tools.closed), ("working", "p2", ["p1"]))

    def test_a_retry_with_a_note_and_a_resume_close_it_too(self):
        for how in (lambda run: self.engine.retry(run, "go"), lambda run: self.engine.resume(run, person=True)):
            with self.subTest(how=how):
                self.setUp()
                run = self.blocked()
                self.fixed()
                run = how(run)
                self.assertEqual((self.tools.closed, run.stands, run.pane), (["p1"], "working", "p2"))

    def test_an_agent_answered_in_its_pane_is_used_as_it_is(self):
        run = self.blocked()
        self.fixed()
        self.tools.statuses[run.agent] = "idle"
        run = self.engine.retry(run)
        self.assertEqual((self.tools.closed, self.tools.started, run.pane), ([], [], "p1"))

    def test_a_retry_keeps_the_pane_of_an_agent_at_a_permission_prompt(self):
        run = self.start()
        self.tools.statuses["ws-fd420d-de-1"], self.tools.screens[run.pane] = "blocked", "Allow edit? | 1. Yes 2. No"
        run = self.later(self.later(run, 0), 10 * 60 + 1)  # the first call starts the prompt timer
        self.assertEqual(run.stands, "stop")
        self.assertTrue(run.reason.startswith("Agent ws-fd420d-de-1 is waiting for an answer in its pane"))
        self.tools.closed.clear()
        started = len(self.tools.started)
        run = self.engine.retry(run)
        self.assertEqual((self.tools.closed, run.pane, len(self.tools.started), run.stands), ([], "p1", started, "working"))

    def test_a_retry_keeps_an_agent_at_an_edit_prompt_with_trust_far_above(self):
        run = self.blocked(self.EDIT)
        self.fixed()
        self.tools.statuses[run.agent] = "blocked"
        run = self.engine.retry(run)
        self.assertEqual((self.tools.closed, self.tools.started, run.pane, run.stands), ([], [], "p1", "working"))
        self.assertEqual(on_screen(self.tools.screen(run.pane)), "a prompt")

    def test_a_retry_keeps_an_agent_at_a_short_edit_prompt_holding_the_word_trust(self):
        for screen in self.SHORT:
            with self.subTest(screen=screen):
                self.setUp()
                run = self.blocked(screen)
                self.fixed()
                self.tools.statuses[run.agent] = "blocked"
                run = self.engine.retry(run)
                self.assertEqual((self.tools.closed, self.tools.started, run.pane, run.stands), ([], [], "p1", "working"))


class FlakyChecks(Case):
    RUN = "https://github.com/o/r/actions/runs/5/job/6"
    RED = {"name": "e2e", "state": "FAILURE", "link": RUN}
    GREEN = {"name": "e2e", "state": "SUCCESS", "link": RUN}
    start, at_ci, later = WorkItemCi.start, WorkItemCi.at_ci, WorkItemCi.later

    def setUp(self):
        super().setUp()
        self.engine.flaky_for = lambda run: ["e2e"]

    def red(self, *more):
        run = self.at_ci()
        self.tools.ci = [self.RED, *more]
        return self.later(run)

    def checks_failed(self):
        return [e["reason"] for e in self.engine.store.history() if e["type"] == "check_failed"]

    def test_it_reruns_once_and_goes_on_when_that_passes(self):
        run = self.red()
        self.assertEqual((run.current["id"], run.phase, self.tools.reruns), ("ci", "pushed", [[self.RUN]]))
        self.assertEqual([(e["rule"], e["reason"]) for e in self.engine.store.history() if e["type"] == "rule_retried"], [("flaky check", "e2e")])
        self.assertEqual(self.engine.advance(run).current["id"], "ci")  # the old result is still showing
        self.tools.ci = [self.GREEN]
        self.assertEqual(self.later(run).stands, "finished")

    def test_red_again_goes_to_the_builder(self):
        run = self.later(self.red())
        self.assertEqual((run.current["id"], len(self.tools.reruns)), ("build", 1))

    def test_a_rerun_refused_by_githubs_limit_waits(self):
        rerun, self.tools.rerun_checks = self.tools.rerun_checks, mock.Mock(side_effect=Limited("used up"))
        run = self.red()
        self.assertEqual((run.stands, run.current["id"], run.github_until, self.checks_failed()), ("working", "ci", self.now, []))
        self.tools.rerun_checks = rerun
        run = self.engine.advance(run)
        self.assertEqual((run.current["id"], self.tools.reruns), ("ci", [[self.RUN]]))

    def test_another_failing_check_goes_straight_to_the_builder(self):
        run = self.red({"name": "unit", "state": "FAILURE", "link": self.RUN})
        self.assertEqual((run.current["id"], self.tools.reruns), ("build", []))

    def test_it_waits_for_the_other_checks_before_the_rerun(self):
        pending = {"name": "unit", "state": "IN_PROGRESS", "link": ""}
        run = self.red(pending)
        self.assertEqual((run.current["id"], self.tools.reruns), ("ci", []))
        self.tools.ci = [self.RED, {**pending, "state": "SUCCESS"}]
        self.later(run)
        self.assertEqual(self.tools.reruns, [[self.RUN]])

    def test_a_check_still_pending_at_the_limit_leaves_the_failure_to_the_builder(self):
        run = self.later(self.red({"name": "unit", "state": "IN_PROGRESS", "link": ""}), 61 * 60)
        self.assertEqual((run.current["id"], self.tools.reruns), ("build", []))

    def test_a_rerun_that_fails_goes_to_the_builder_and_isnt_counted(self):
        self.tools.rerun_checks = mock.Mock(side_effect=ToolError("only a GitHub Actions check can be rerun"))
        run = self.red()
        self.assertEqual((run.current["id"], run.ruled), ("build", {}))
        self.assertIn("only a GitHub Actions check", self.checks_failed()[0])

class Stacked(Case):
    """A work item blocked by another starts on top of that one's open PR, and follows it until it merges."""

    def below(self, **changes):
        run = Run(repo="repo", key="DE-0", repo_path=str(self.root), base="main", pipeline=to_draft(), branch="workshop/de-0", pr="https://example.test/pr/0", stands="finished")
        for name, value in changes.items():
            setattr(run, name, value)
        self.engine.save(run)
        return run

    def start(self):
        self.below()
        return self.engine.start("repo", "DE-1", self.root, "workshop/de-0", to_draft(), self.source, below="DE-0")

    def stacked(self, **changes):
        run = self.start()
        run.phase, run.unvetted, run.stands = "", "", "finished"  # as a clean end leaves it
        for name, value in changes.items():
            setattr(run, name, value)
        self.engine.save(run)
        return run

    def listed(self, name):
        return [(t["work_item"], t["after"]) for t in self.engine.store.read(f"workstreams/{name}/record.json").get("work_items", [])]

    def test_a_stacked_start_records_the_stack_under_its_bottom_layer_before_the_brief(self):
        self.below(key="DE-00", branch="workshop/de-00")
        self.below(below="DE-00")
        self.engine.start("repo", "DE-1", self.root, "workshop/de-0", to_draft(), self.source, below="DE-0")
        self.assertEqual(self.listed("repo--DE-00"), [("repo/DE-00", ""), ("repo/DE-0", "repo/DE-00"), ("repo/DE-1", "repo/DE-0")])

    def test_a_stack_never_split_keeps_what_the_work_items_before_agreed(self):
        class Upstream(FakeSource):
            def upstream(self, key):
                return [("DE-0", "Edges go to DE-1.")]

        self.source = Upstream()
        self.engine.source_for = lambda run: self.source
        run = self.start()
        self.assertEqual(self.listed("repo--DE-0"), [("repo/DE-0", ""), ("repo/DE-1", "repo/DE-0")])
        self.assertEqual(
            (self.engine.store.files(run) / "work-item.md").read_text(encoding="utf-8"),
            "# DE-1: Title\n\nBody\n"
            "\n## Where this branch starts\n\nThis branch starts from `workshop/de-0`, the branch of DE-0, whose PR hasn't merged yet. "
            "Build only this work item's part, on top of it. Where the work item says to wait for DE-0 to merge, or to start from another branch, ignore that: "
            "workshop keeps this branch on top of DE-0, and moves it onto the base once that PR merges.\n"
            "\n## What the work items before it agreed\n\nThis work item is blocked by the work items below. Work one of them hands to this work item is in scope here.\n"
            "\n### DE-0\n\nEdges go to DE-1.\n",
        )

    def test_a_stacked_start_joins_the_record_of_the_work_item_below(self):
        workstreams.split(self.engine.store, "repo", [("DE-7", ""), ("DE-0", "DE-7")], "The design.")
        self.start()
        self.assertEqual(self.listed("repo--DE-7")[-1], ("repo/DE-1", "repo/DE-0"))
        self.assertEqual(self.listed("repo--DE-0"), [])
        self.assertIn("The design.", (self.engine.store.files(self.engine.store.load("repo", "DE-1")) / "work-item.md").read_text(encoding="utf-8"))

    def test_joining_a_record_leaves_out_the_work_items_below_it(self):
        self.below(key="DE-00", branch="workshop/de-00")
        self.below(below="DE-00")
        workstreams.split(self.engine.store, "repo", [("DE-7", ""), ("DE-0", "DE-7")], "The design.")
        self.engine.start("repo", "DE-1", self.root, "workshop/de-0", to_draft(), self.source, below="DE-0")
        self.assertEqual(self.listed("repo--DE-7"), [("repo/DE-7", ""), ("repo/DE-0", "repo/DE-7"), ("repo/DE-1", "repo/DE-0")])

    def test_joining_a_record_adds_the_layers_between(self):
        self.below(key="DE-00", branch="workshop/de-00")
        self.below(below="DE-00")
        workstreams.split(self.engine.store, "repo", [("DE-7", ""), ("DE-00", "DE-7")], "The design.")
        self.engine.start("repo", "DE-1", self.root, "workshop/de-0", to_draft(), self.source, below="DE-0")
        self.assertEqual(self.listed("repo--DE-7"), [("repo/DE-7", ""), ("repo/DE-00", "repo/DE-7"), ("repo/DE-0", "repo/DE-00"), ("repo/DE-1", "repo/DE-0")])

    def test_a_stacked_start_of_a_listed_part_adds_nothing(self):
        workstreams.split(self.engine.store, "repo", [("DE-0", ""), ("DE-1", "DE-0")], "The design.")
        before = self.listed("repo--DE-0")
        self.start()
        self.assertEqual((self.listed("repo--DE-0"), [p.name for p in (self.engine.store.root / "workstreams").iterdir()]), (before, ["repo--DE-0"]))

    def test_it_starts_on_the_branch_below_with_that_blocker_let_through(self):
        run = self.start()
        self.assertEqual(self.source.guarded_below, "DE-0")
        self.assertEqual((run.base, run.below, run.below_head), ("workshop/de-0", "DE-0", "abc123"))
        brief = (self.kept() / "work-item.md").read_text(encoding="utf-8")
        self.assertIn("starts from `workshop/de-0`, the branch of DE-0", brief)
        self.assertIn("on top of the PR for DE-0", self.source.reports[0])

    def test_it_follows_new_commits_on_the_pr_below(self):
        run = self.stacked(pr="https://example.test/pr/1")
        self.tools.tips = {"workshop/de-0": "new"}
        self.tools.ancestor = False
        run = self.engine.restack(run)
        self.assertEqual(self.tools.moved, [("workshop/de-0", "abc123")])
        self.assertEqual(self.tools.forced, [run.branch])
        self.assertEqual((run.base, run.below_head), ("workshop/de-0", "new"))

    def pushed_below_and_beside(self, **changes):
        """A stacked PR with new commits below it, and a commit on its own branch on origin that the checkout doesn't hold."""
        run = self.stacked(pr="https://example.test/pr/1", **changes)
        self.tools.tips = {"workshop/de-0": "new", run.branch: "beside"}
        self.tools.ancestor = False
        return run

    def test_a_restack_names_the_commit_it_replaces(self):
        run = self.pushed_below_and_beside()
        self.tools.made = ["beside"]  # an agent's own push, which `run.pushed` doesn't hold
        self.engine.restack(run)
        self.assertEqual((self.tools.forced, self.tools.leases), ([run.branch], ["beside"]))

    def assert_card_kept(self, run, said):
        """A run that waits keeps its card through two ticks, and you get one notice."""
        card = run.stands, run.reason, run.reason_code, run.step
        self.assertEqual(card[0], "wait")
        for _ in range(2):
            run = self.engine.restack(run)
            self.assertEqual((run.stands, run.reason, run.reason_code, run.step), card)
        self.assertEqual(len([b for b in self.tools.bodies if said in b]), 1)
        self.assertEqual(len([e for e in self.engine.store.events(run) if e["type"] == "check_failed" and said in e["reason"]]), 1)
        self.assertFalse(hasattr(self.tools, "forced"))

    WAITS = ({"reason": "handover needs your approval.", "reason_code": "gate"}, {"reason": "Ask: Which name?", "reason_code": "question"})

    def test_a_push_by_someone_else_leaves_the_card_of_a_waiting_layer(self):
        for wait in self.WAITS:
            with self.subTest(wait["reason_code"]):
                self.setUp()
                run = self.pushed_below_and_beside(stands="wait", **wait)
                self.assert_card_kept(run, f"Someone else pushed to {run.branch}")
                self.assertFalse(hasattr(self.tools, "moved"))

    def test_work_of_theirs_a_push_would_lose_leaves_the_card_until_you_answer(self):
        for wait in self.WAITS:
            with self.subTest(wait["reason_code"]):
                self.setUp()
                run = self.pushed_below_and_beside(stands="wait", **wait)
                self.tools.made, self.tools.at_risk = ["beside"], [Lost("abc1234", "Ann", "git cherry-pick abc1234")]
                self.assert_card_kept(run, "would drop work that isn't clearly this run's: abc1234 by `Ann`")
                run.stands = "working"
                run = self.engine.restack(run)
                self.assertEqual((run.stands, run.reason_code, hasattr(self.tools, "forced")), ("stop", "changed", False))

    def test_a_closed_pr_below_and_a_third_conflict_leave_the_card_of_a_waiting_layer(self):
        for wait in self.WAITS:
            with self.subTest("closed", wait=wait["reason_code"]):
                self.setUp()
                run = self.stacked(stands="wait", **wait)
                self.below(landed="closed")
                self.assert_card_kept(run, "nothing to sit on")
            with self.subTest("conflict", wait=wait["reason_code"]):
                self.setUp()
                run = self.stacked(stands="wait", **wait)
                run.pipeline["steps"] += [dict(RESTACK_STEP)] * RESTACKS
                self.tools.tips = {"workshop/de-0": "new"}
                self.tools.ancestor, self.tools.conflict = False, True
                self.assert_card_kept(run, "conflict again")

    def test_a_push_by_someone_else_is_told_once_on_a_finished_layer(self):
        run = self.pushed_below_and_beside()
        self.engine.restack(run)
        self.engine.restack(run)
        self.assertEqual((run.stands, hasattr(self.tools, "moved"), hasattr(self.tools, "forced")), ("finished", False, False))
        (body,) = [b for b in self.tools.bodies if "Someone else pushed to" in b]
        self.assertIn(run.branch, body)

    def refused_after_your_merge(self, **changes):
        """A stacked PR whose checkout holds `theirs`, the tip on origin, when its forced push fails. The move has then written your merge again."""
        run = self.stacked(pr="https://example.test/pr/1", **changes)
        self.tools.tips = {"workshop/de-0": "new", run.branch: "theirs"}
        with mock.patch.object(self.tools, "force_push", side_effect=ToolError("GitHub is down")):
            self.engine.restack(run)
        self.tools.ancestor = False
        return self.engine.store.load(run.repo, run.key)

    def test_a_forced_push_that_failed_is_tried_again_after_your_merge(self):
        run = self.engine.restack(self.refused_after_your_merge())
        self.assertEqual((run.stands, self.tools.leases), ("finished", ["theirs"]))

    def test_a_commit_pushed_after_your_merge_still_holds_the_move(self):
        run = self.refused_after_your_merge(stands="wait", **self.WAITS[0])
        self.tools.tips[run.branch] = "newer"
        self.assert_card_kept(run, f"Someone else pushed to {run.branch}")

    def test_nothing_moves_while_the_pr_below_stays_put(self):
        run = self.stacked()
        self.tools.tips = {"workshop/de-0": "abc123"}
        self.engine.restack(run)
        self.assertFalse(hasattr(self.tools, "moved"))

    def test_once_the_pr_below_merges_it_moves_onto_the_base(self):
        run = self.stacked(pr="https://example.test/pr/1")
        self.below(merged_by="me")
        self.tools.tips = {"main": "merged"}
        self.tools.ancestor = False
        run = self.engine.restack(run)
        self.assertEqual(self.tools.moved, [("main", "abc123")])
        self.assertEqual(self.tools.retargeted, ("https://example.test/pr/1", "main"))
        self.assertEqual((run.base, run.below, run.below_head), ("main", "", ""))

    def test_a_run_stopped_for_its_budget_is_left_alone(self):
        run = self.stacked(stands="wait", over_budget=True)
        self.tools.tips = {"workshop/de-0": "new"}
        self.tools.ancestor, self.tools.conflict = False, True
        run = self.engine.restack(run)
        self.assertEqual((run.stands, run.over_budget, hasattr(self.tools, "moved")), ("wait", True, False))
        self.assertNotIn("restack", [s["id"] for s in run.pipeline["steps"]])

    def test_it_never_moves_while_an_agent_works_in_the_checkout(self):
        run = self.stacked(stands="working", phase="prompted")
        self.tools.tips = {"workshop/de-0": "new"}
        self.engine.restack(run)
        self.assertFalse(hasattr(self.tools, "moved"))

    def test_it_never_moves_while_a_fix_is_live_on_its_pr(self):
        run = self.stacked(pr="https://example.test/pr/1")
        fix = Run(repo="repo", key="ci-1", repo_path=str(self.root), base="workshop/de-0", pipeline=to_draft(), pr=run.pr, stands="wait", fixing=True)
        self.engine.save(fix)
        self.tools.tips, self.tools.ancestor = {"workshop/de-0": "new"}, False
        self.engine.restack(run)
        self.assertFalse(hasattr(self.tools, "moved"))
        fix.landed = "green"
        self.engine.save(fix)
        self.engine.restack(run)
        self.assertEqual(self.tools.forced, [run.branch])

    def test_before_its_pr_opens_other_runs_without_one_dont_hold_it(self):
        run = self.stacked()
        self.engine.save(Run(repo="repo", key="DE-9", repo_path=str(self.root), base="main", pipeline=to_draft(), stands="working"))
        self.tools.tips, self.tools.ancestor = {"workshop/de-0": "new"}, False
        self.engine.restack(run)
        self.assertEqual(self.tools.moved, [("workshop/de-0", "abc123")])

    def test_a_settled_layer_held_by_a_closed_pr_below_is_back_on_your_pile(self):
        run = self.stacked()
        store = self.engine.store
        with mock.patch("workshop.store.now", return_value="2026-01-01T00:00:00Z"):
            store.note("repo", "DE-1", "claimed", override=False, restart=False)

        def look():
            standing = Standing.of(store, self.engine.reviewable, time.time())
            standing.keep(store)
            return [w.ref for w in standing.waiting()]

        self.assertNotIn(("repo", "DE-1"), look())
        self.assertIn("repo/DE-1", store.read(SETTLED))
        self.below(landed="closed")
        self.engine.restack(run)
        for _ in range(3):
            self.assertIn(("repo", "DE-1"), look())

    def restacked_with_approvals(self, standing):
        run = self.stacked(pr="https://example.test/pr/1")
        self.tools.standing = standing
        self.tools.tips, self.tools.ancestor = {"workshop/de-0": "new"}, False
        return self.engine.restack(run)

    def compare(self, standing, after=60):
        self.tools.standing = standing
        self.now += after
        check_approvals(self.engine)
        return self.engine.store.read(APPROVALS)

    def losses(self):
        return [(e["key"], e["pr"], e["who"]) for e in self.engine.store.history() if e["type"] == "approvals_lost"]

    def test_an_approval_lost_to_a_restack_is_listed(self):
        run = self.restacked_with_approvals({"https://example.test/pr/1": ["ana"]})
        self.tools.notes.clear()
        self.assertEqual(self.compare({})[run.pr]["lost"], ["ana"])
        self.compare({})
        self.assertEqual(self.losses(), [("DE-1", run.pr, ["ana"])])
        self.assertEqual(self.tools.notes, ["Workshop: DE-1 lost an approval"])
        self.assertIn(f"workshop rerequest {run.pr}", self.tools.bodies[-1])

    def test_an_unchanged_approval_isnt_listed(self):
        run = self.restacked_with_approvals({"https://example.test/pr/1": ["ana"]})
        self.tools.notes.clear()
        self.assertEqual(self.compare({run.pr: ["ana"]}), {})
        self.assertEqual((self.losses(), self.tools.notes), ([], []))

    def test_a_check_too_soon_after_the_push_leaves_the_snapshot_waiting(self):
        run = self.restacked_with_approvals({"https://example.test/pr/1": ["ana"]})
        self.assertEqual(self.compare({}, after=59)[run.pr]["had"], ["ana"])
        self.assertEqual(self.losses(), [])

    def test_a_failed_comparison_is_tried_again(self):
        run = self.restacked_with_approvals({"https://example.test/pr/1": ["ana"]})
        with mock.patch.object(self.tools, "approvers", side_effect=ToolError("gh is down")):
            self.assertEqual(self.compare({})[run.pr]["had"], ["ana"])
        self.assertEqual(self.compare({}, after=0)[run.pr]["lost"], ["ana"])

    def moves(self, kind):
        return [e for e in self.engine.store.history() if e.get("held_as", e["type"]) == kind]

    def test_a_restack_records_the_layer_below_where_it_sat_and_where_it_went(self):
        run = self.stacked(pr="https://example.test/pr/1")
        self.tools.tips, self.tools.ancestor = {"workshop/de-0": "new"}, False
        self.engine.restack(run)
        (moved,) = self.moves("restacked")
        self.assertEqual((moved["below"], moved["was"], moved["now"], moved["merged"], moved["head"]), ("DE-0", "abc123", "new", False, self.tools.heads[0]))

    def test_a_conflict_records_the_same_move_as_the_restack_after_it_will(self):
        run = self.stacked(pr="https://example.test/pr/1")
        self.tools.tips, self.tools.ancestor, self.tools.conflict = {"workshop/de-0": "new"}, False, True
        self.engine.restack(run)
        (moved,) = self.moves("conflict")
        self.assertEqual((moved["below"], moved["was"], moved["now"], moved["merged"]), ("DE-0", "abc123", "new", False))

    def test_a_merge_is_recorded_as_one_with_the_layer_it_replaced(self):
        run = self.stacked(pr="https://example.test/pr/1")
        self.below(merged_by="me")
        self.tools.tips, self.tools.ancestor = {"main": "merged"}, False
        self.engine.restack(run)
        (moved,) = self.moves("restacked")
        self.assertEqual((moved["below"], moved["merged"], moved["onto"]), ("DE-0", True, "main"))

    def test_once_the_layer_below_merges_the_brief_stops_saying_it_starts_from_that_branch_and_the_next_prompt_says_so(self):
        run = self.stacked(pr="https://example.test/pr/1")
        self.assertIn("starts from `workshop/de-0`", (self.kept() / "work-item.md").read_text(encoding="utf-8"))
        self.below(merged_by="me")
        self.tools.tips, self.tools.ancestor = {"main": "merged"}, False
        run = self.engine.restack(run)
        self.assertNotIn("starts from `workshop/de-0`", (self.kept() / "work-item.md").read_text(encoding="utf-8"))
        self.assertTrue(self.engine.store.load("repo", "DE-1").work_item_changed)

    def test_a_brief_that_cant_be_written_after_the_move_leaves_the_move_standing_and_is_logged(self):
        run = self.stacked(pr="https://example.test/pr/1")
        self.below(merged_by="me")
        self.tools.tips, self.tools.ancestor = {"main": "merged"}, False
        (self.kept() / "ticket.json").unlink()  # as in a run from before workshop kept one
        with mock.patch.object(self.source, "get", side_effect=ToolError("no answer")):
            run = self.engine.restack(run)
        self.assertEqual((run.base, run.below_head, self.engine.store.load("repo", "DE-1").work_item_changed), ("main", "", False))
        self.assertIn("the brief after the move: no answer", [e.get("reason") for e in self.engine.store.history()])

    def test_a_move_onto_the_layer_below_leaves_the_brief_alone(self):
        run = self.stacked(pr="https://example.test/pr/1")
        self.tools.tips, self.tools.ancestor = {"workshop/de-0": "new"}, False
        self.engine.restack(run)
        self.assertFalse(self.engine.store.load("repo", "DE-1").work_item_changed)

    def test_the_agent_that_resolves_a_conflict_leaves_the_changed_brief_for_the_one_that_read_the_old(self):
        run = self.stacked(pr="https://example.test/pr/1", work_item_changed=True)
        run.step = len(run.pipeline["steps"])
        self.tools.tips, self.tools.ancestor, self.tools.conflict = {"workshop/de-0": "new"}, False, True
        run = self.engine.advance(self.engine.restack(run))
        self.assertNotIn("work-item.md` changed", " ".join(text for _, text in self.tools.prompts))
        self.assertTrue(self.engine.store.load("repo", "DE-1").work_item_changed)

    def test_a_merged_prs_approvals_are_forgotten(self):
        self.restacked_with_approvals({"https://example.test/pr/1": ["ana"]})
        run = self.engine.store.load("repo", "DE-1")
        run.merged_by = "me"
        self.engine.save(run)
        self.assertEqual((self.compare({}), self.losses()), ({}, []))

    def test_the_snapshot_covers_the_prs_stacked_above_the_one_pushed(self):
        for key, below, number in (("DE-2", "DE-1", 2), ("DE-3", "DE-2", 3)):
            self.engine.save(Run(repo="repo", key=key, repo_path=str(self.root), base="main", pipeline=to_draft(), pr=f"https://example.test/pr/{number}", stands="finished", below=below))
        urls = [f"https://example.test/pr/{n}" for n in (0, 1, 2, 3)]
        self.restacked_with_approvals({url: ["ana"] for url in urls})
        self.assertEqual(sorted(self.engine.store.read(APPROVALS)), urls[1:])
        self.compare({urls[1]: ["ana"]})
        self.assertEqual(self.losses(), [("DE-2", urls[2], ["ana"]), ("DE-3", urls[3], ["ana"])])

    def test_a_second_push_before_the_check_keeps_what_was_approved_before_the_first(self):
        run = self.restacked_with_approvals({"https://example.test/pr/1": ["ana"]})
        self.tools.standing, self.tools.tips = {}, {"workshop/de-0": "newer"}
        self.engine.restack(run)
        self.assertEqual(self.compare({})[run.pr]["lost"], ["ana"])

    def test_approvals_that_cant_be_read_dont_hold_up_the_push(self):
        with mock.patch.object(self.tools, "approvers", side_effect=ToolError("gh is down")):
            run = self.restacked_with_approvals({})
        self.assertEqual((self.tools.forced, self.engine.store.read(APPROVALS)), ([run.branch], {}))
        self.assertIn("approvals before a push: gh is down", [e.get("reason") for e in self.engine.store.history()])

    def test_a_conflict_goes_to_a_fresh_agent_then_back_to_waiting_on_the_pr(self):
        run = self.stacked(pr="https://example.test/pr/1")
        run.step = len(run.pipeline["steps"])
        self.tools.tips = {"workshop/de-0": "new"}
        self.tools.ancestor, self.tools.conflict = False, True
        run = self.engine.restack(run)
        self.assertEqual((run.stands, run.current["id"]), ("working", "restack"))
        self.assertIn("git fetch --no-tags origin +refs/heads/workshop/de-0:refs/remotes/origin/workshop/de-0 && git rebase --onto refs/remotes/origin/workshop/de-0 abc123", (self.kept() / "onto.md").read_text(encoding="utf-8"))
        run = self.engine.advance(run)
        self.assertEqual((self.tools.models["ws-fd420d-de-1-restack-1"], self.tools.advisors["ws-fd420d-de-1-restack-1"]), ("sonnet", ""))
        reports, kept = len(self.source.reports), len(self.tools.kept)
        run = self.finish_agent(run, "ws-fd420d-de-1-restack-1", "restack", "VERDICT: DONE\n")
        self.assertEqual(run.stands, "finished")
        self.assertEqual(len(self.tools.kept), kept + 1)  # your-review's agent resumes on its own settings, not the restack's
        lead = run.pipeline["steps"][0]
        self.assertEqual(self.tools.kept[-1][1:], (lead.get("model", ""), lead.get("advisor", ""), lead.get("effort", "medium"), "1h"))
        self.assertEqual(self.engine.store.read("local-settings.json")[run.worktree]["wrote"], self.tools.local)
        self.assertEqual(len(self.source.reports), reports)  # delivered before, so nothing is posted again

    def restacked(self):
        run = self.stacked(pr="https://example.test/pr/1")
        run.step = len(run.pipeline["steps"])
        self.tools.tips = {"workshop/de-0": "new"}
        self.tools.ancestor, self.tools.conflict = False, True
        run = self.engine.advance(self.engine.restack(run))
        self.tools.statuses[run.agent] = "idle"
        return self.finish_agent(run, "ws-fd420d-de-1-restack-1", "restack", "VERDICT: DONE\n")

    def test_a_plain_restack_tells_the_your_review_agent_nothing(self):
        self.restacked()
        self.assertFalse(any(name == "ws-fd420d-de-1" and "Rework round" in text for name, text in self.tools.prompts))

    def test_a_rework_that_ends_in_a_restack_tells_the_your_review_agent(self):
        run = self.restacked()
        self.tools.conflict = False
        (self.kept() / "rework.md").write_text("Rename x to y.", encoding="utf-8")
        run = self.engine.rework(run)
        verdicts = {"ai-review": "VERDICT: PASS\n"}
        while run.stands == "working" and run.current and run.current["kind"] == "agent":
            run = self.finish_agent(run, run.step_agent or run.agent, run.current["id"], verdicts.get(run.current["id"], "done"))
        self.assertEqual((run.stands, run.reason, run.current and run.current["id"]), ("finished", "", None))
        self.assertEqual(self.tools.prompts[-1][0], "ws-fd420d-de-1")
        self.assertIn("Rework round 1 has landed: build done", self.tools.prompts[-1][1])
        self.assertFalse(self.engine.store.load("repo", "DE-1").reworked)

    def test_a_rework_that_ends_in_a_restack_is_handed_over_again(self):
        run = self.restacked()
        self.tools.conflict = False
        finished = lambda: sum(e["type"] == "finished" for e in self.engine.store.events(run))  # noqa: E731
        reports, reloads, before = len(self.source.reports), len(self.tools.reloads), finished()
        (self.kept() / "rework.md").write_text("Rename x to y.", encoding="utf-8")
        run = self.engine.rework(run)
        verdicts = {"ai-review": "VERDICT: PASS\n"}
        while run.stands == "working" and run.current and run.current["kind"] == "agent":
            run = self.finish_agent(run, run.step_agent or run.agent, run.current["id"], verdicts.get(run.current["id"], "done"))
        self.assertIn("Draft PR ready", self.source.reports[-1])
        self.assertGreater(len(self.source.reports), reports)
        self.assertGreater(len(self.tools.reloads), reloads)
        self.assertEqual(finished(), before + 1)
        self.assertIn("Workshop: DE-1 ready", " ".join(self.tools.notes))

    def test_a_pr_below_that_merged_mid_build_moves_it_before_its_pr_opens(self):
        run = self.start()
        self.below(merged_by="me")
        self.tools.tips = {"main": "merged"}
        self.tools.ancestor, self.tools.tracked = False, ["a.py"]  # the agents' work stays uncommitted until open-pr
        verdicts = {"tasks": "VERDICT: READY\n", "ai-review": "VERDICT: PASS\n"}
        while run.current and run.current["kind"] == "agent":
            self.assertFalse(hasattr(self.tools, "moved"))
            step = run.current["id"]
            run = self.finish_agent(run, run.step_agent or run.agent, step, verdicts.get(step, "done"))
        self.assertEqual(self.tools.moved, [("main", "abc123")])
        self.assertEqual((run.base, run.below, self.tools.created), ("main", "", 1))

    def test_a_restack_done_is_passed_over_on_the_next_round(self):
        run = self.stacked(pr="https://example.test/pr/1")
        run.step = len(run.pipeline["steps"])
        self.tools.tips = {"workshop/de-0": "new"}
        self.tools.ancestor, self.tools.conflict = False, True
        run = self.engine.advance(self.engine.restack(run))
        run = self.finish_agent(run, "ws-fd420d-de-1-restack-1", "restack", "VERDICT: DONE\n")
        self.assertEqual(sorted(p.name for p in self.kept().glob("onto*.md")), ["onto-1.md"])
        run.stands, run.step = "working", len(run.pipeline["steps"]) - 1
        run = self.engine.advance(run)
        self.assertEqual(run.stands, "finished")
        self.assertNotIn("ws-fd420d-de-1-restack-2", str(self.tools.__dict__))

    def test_repeated_conflicts_wait_on_you(self):
        run = self.stacked()
        run.pipeline["steps"] += [dict(RESTACK_STEP)] * RESTACKS
        self.tools.tips = {"workshop/de-0": "new"}
        self.tools.ancestor, self.tools.conflict = False, True
        run = self.engine.restack(run)
        self.assertEqual(run.stands, "stop")
        self.assertIn("conflict again. Run git rebase --onto refs/remotes/origin/workshop/de-0 abc123 in ", run.reason)

    def conflicted_onto(self, branch, restacks=0):
        run = self.stacked()
        self.below(branch=branch)
        run.pipeline["steps"] += [dict(RESTACK_STEP)] * restacks
        self.tools.tips = {branch: "new"}
        self.tools.ancestor, self.tools.conflict = False, True
        return self.engine.restack(run)

    def test_an_agent_given_a_restack_conflict_counts_as_a_clash_and_a_clean_restack_does_not(self):
        run = self.stacked()
        self.tools.tips, self.tools.ancestor = {"workshop/de-0": "new"}, False
        run = self.engine.restack(run)
        self.assertEqual((run.below_head, run.clashes), ("new", 0))
        self.tools.tips, self.tools.conflict = {"workshop/de-0": "newer"}, True
        self.assertEqual(self.engine.restack(run).clashes, 1)

    def test_a_restack_agent_yet_to_start_is_not_counted_again_by_the_next_tick(self):
        self.conflicted_onto("workshop/de-0")  # the save, then nothing: a crash, or no free slot
        self.engine = self.fresh_engine()
        tick.restack_all(self.engine)
        run = self.engine.store.load("repo", "DE-1")
        self.assertEqual((run.clashes, [s["id"] for s in run.pipeline["steps"]].count("restack")), (1, 1))

    def test_the_command_to_paste_after_repeated_conflicts_runs_nothing_in_the_name(self):
        run = self.conflicted_onto(NASTY, RESTACKS)
        self.assertEqual(told(run.reason), (["got"], ["rebase", "--onto", f"refs/remotes/origin/{NASTY}", "abc123"]))

    def test_the_command_an_agent_runs_to_move_the_branch_runs_nothing_in_the_name(self):
        self.conflicted_onto(NASTY)
        fetch = ["fetch", "--no-tags", "origin", f"+refs/heads/{NASTY}:refs/remotes/origin/{NASTY}"]
        self.assertEqual(pasted((self.kept() / "onto.md").read_text(encoding="utf-8")), (["got"], fetch + ["rebase", "--onto", f"refs/remotes/origin/{NASTY}", "abc123"]))

    def test_a_closed_pr_below_stops_it(self):
        run = self.stacked()
        self.below(landed="closed")
        run = self.engine.restack(run)
        self.assertEqual(run.stands, "stop")
        self.assertIn("nothing to sit on", run.reason)

if __name__ == "__main__":
    unittest.main()
