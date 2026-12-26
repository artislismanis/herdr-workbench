import isolation  # noqa: F401
import json
import shutil
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.boardview import doing, full_pile, heading  # noqa: E402
from workshop.engine import PROD_CHECK, Engine, Park  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.sources import WorkItem  # noqa: E402
from workshop.store import Run, Store  # noqa: E402
from workshop.tick import check_work_items  # noqa: E402
from workshop.tools import Tools  # noqa: E402
from fakes import FakeSource, FakeThrottle, FakeTools, to_draft  # noqa: E402


class Deploy(unittest.TestCase):
    URL = "https://example.test/o/r/pull/9"

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.tools, self.source = FakeTools(self.root), FakeSource()
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: self.source, FakeThrottle(), clock=lambda: 1000.0)

    def delivered(self, **fields):
        run = Run(repo="r", key="7", repo_path=str(self.root), base="dev", pipeline=to_draft(), stands="finished", step=5, pr=self.URL, opened=True, worktree=str(self.tools.work), **fields)
        self.tools.work.mkdir(exist_ok=True)
        self.engine.store.save(run)
        return run

    def merged(self, base, body="", commit="abc"):
        self.tools.pr = {"state": "MERGED", "isDraft": False, "reviewDecision": "APPROVED", "headRefOid": "one", "baseRefName": base, "body": body, "mergeCommit": {"oid": commit}}

    def test_a_merge_to_main_is_prod_and_ends_it(self):
        self.merged("main")
        run = self.engine.land(self.delivered())
        self.assertEqual((run.landed, run.deployed, run.label, self.source.moves[-1]), ("merged", "prod", "in prod", "merged"))

    def test_a_merge_to_preprod_keeps_the_work_item_open(self):
        for base in ("dev", "preprod"):
            self.source.moves.clear()
            self.merged(base)
            run = self.engine.land(self.delivered())
            self.assertEqual((run.landed, run.deployed, run.label, self.source.moves), ("", "preprod", "preprod", ["preprod"]))

    def test_preprod_takes_the_worktree_but_keeps_watching(self):
        self.merged("dev")
        run = self.engine.land(self.delivered())
        self.assertEqual((run.worktree, len(self.tools.removed)), ("", 1))
        self.assertEqual((run.stands, run.landed), ("finished", ""))

    def test_it_lands_once_it_reaches_prod(self):
        self.merged("dev")
        run = self.engine.land(self.delivered())
        self.tools.reaches = True
        self.engine.clock = lambda: 1000.0 + PROD_CHECK
        run = self.engine.land(run)
        self.assertEqual((run.landed, run.deployed, self.source.moves[-1]), ("merged", "prod", "merged"))
        self.assertEqual(self.tools.asked_reach[-1][1:], (self.URL, "abc", ["main", "master"]))

    def test_a_merge_without_approval_is_logged_once_with_who(self):
        self.merged("dev")
        self.tools.pr |= {"reviewDecision": "", "mergedBy": {"login": "me"}}
        run = self.engine.land(self.delivered())
        self.engine.land(run)
        merges = [e for e in self.engine.store.history() if e["type"] == "merged"]
        self.assertEqual([(e["by"], e["approved"]) for e in merges], [("me", False)])

    def test_checks_for_after_the_merge_run_at_the_first_merge(self):
        for body in ("## For reviewer\n\n- [ ] After merge, the runs list each pin.", "## After merge\n\n- Read the alerts."):
            self.merged("dev", body)
            run = self.engine.land(self.delivered())
            self.assertEqual((run.stands, run.current["id"], run.deployed, run.worktree), ("working", "after-merge", "preprod", ""))

    def test_the_checks_start_from_a_new_branch_off_the_base(self):
        self.merged("dev", "## After merge\n\n- x")
        run = self.engine.land(self.delivered(reviewed="abc"))
        self.tools.follow_pr = mock.Mock(side_effect=AssertionError("fetched the PR branch"))
        self.engine._prepare(run)
        self.assertEqual(run.branch, "workshop/7-after-merge")

    def test_the_checkout_for_the_checks_goes_once_they_pass(self):
        self.merged("dev", "## After merge\n\n- x")
        run = self.engine.land(self.delivered())
        self.engine._prepare(run)
        self.tools.heads = ["base-tip"]  # its head is the base's, never the PR's
        run.step += 1
        self.engine._finish(run)
        removed = len(self.tools.removed)
        run = self.engine.land(run)
        self.assertEqual((run.worktree, len(self.tools.removed)), ("", removed + 1))

    def test_the_checks_are_added_once(self):
        self.merged("dev", "## After merge\n\n- x")
        run = self.engine.land(self.delivered())
        run.stands = "finished"
        self.engine.land(run)
        self.assertEqual([s["id"] for s in run.pipeline["steps"]].count("after-merge"), 1)

    def test_once_the_checks_pass_it_follows_the_pr_on_to_prod(self):
        self.merged("dev", "## After merge\n\n- x")
        run = self.engine.land(self.delivered())
        run.step += 1
        self.engine._finish(run)
        self.assertEqual((run.stands, run.landed), ("finished", ""))
        self.tools.reaches = True
        self.engine.clock = lambda: 1000.0 + PROD_CHECK
        run = self.engine.land(run)
        self.assertEqual((run.landed, run.deployed), ("merged", "prod"))
        self.assertEqual([e["environment"] for e in self.engine.store.history() if e["type"] == "deployed"], ["preprod", "prod"])

    def checked(self, asked, verdict="FAILED"):
        """An after-merge step that ran, and left this in fix-pr.json."""
        self.merged("dev", "## After merge\n\n- x")
        run = self.engine.advance(self.engine.land(self.delivered()))
        files = self.engine.store.files(run)
        (files / "after-merge.md").write_text(f"A check fails.\n\nVERDICT: {verdict}\n")
        if asked is not None:
            (files / "fix-pr.json").write_text(asked if isinstance(asked, str) else json.dumps(asked))
        self.tools.pr, self.tools.created = "", 0
        self.tools.statuses[run.step_agent] = "idle"
        return run, files

    FIX = {"branch": "fix/pins", "title": "Fix the pins", "body": "Fixes a check."}

    def test_workshop_opens_the_draft_for_a_fix_after_the_merge(self):
        run, files = self.checked(self.FIX)
        with mock.patch.object(self.tools, "create_pr", return_value="https://example.test/o/r/pull/8") as created, mock.patch.object(self.tools, "find_pr", return_value=""):
            run = self.engine.advance(run)
        created.assert_called_once_with(mock.ANY, "fix/pins", "dev", "Fix the pins", "Fixes a check.")
        report = (files / "after-merge.md").read_text()
        self.assertTrue(report.endswith("Draft PR for the fix: https://example.test/o/r/pull/8\n\nVERDICT: FAILED\n"), report)
        self.assertEqual(run.stands, "stop")
        self.assertIn("A check after the merge failed", run.reason)

    def test_one_already_open_isnt_opened_twice(self):
        run, files = self.checked(self.FIX)
        with mock.patch.object(self.tools, "create_pr") as created, mock.patch.object(self.tools, "find_pr", return_value="https://example.test/o/r/pull/8"):
            self.engine.advance(run)
        created.assert_not_called()
        self.assertIn("pull/8", (files / "after-merge.md").read_text())

    def test_a_file_that_cant_be_trusted_stops_the_run_and_opens_nothing(self):
        bad = ("not json", "[]", {"branch": "fix"}, self.FIX | {"title": 3}, self.FIX | {"title": " "}, self.FIX | {"branch": ""}, self.FIX | {"branch": "dev"},
               self.FIX | {"branch": "refs/heads/dev"}, self.FIX | {"branch": "someone:fix"}, self.FIX | {"branch": "--web"})
        for asked in bad:
            with self.subTest(asked=asked):
                self.setUp()
                run, _ = self.checked(asked, "PASS")
                with mock.patch.object(self.tools, "create_pr") as created:
                    run = self.engine.advance(run)
                created.assert_not_called()
                self.assertEqual((run.stands, run.current["id"]), ("stop", "after-merge"))
                self.assertIn("no PR was opened", run.reason)

    def test_a_new_round_starts_without_the_last_ones_file(self):
        run, files = self.checked(None, "LATER")
        (files / "fix-pr.json").write_text(json.dumps(self.FIX))
        run.phase = ""
        self.engine._prompt_agent(run, run.current)
        self.assertFalse((files / "fix-pr.json").exists())

    def test_later_waits_then_runs_the_step_again_and_gives_up_after_three(self):
        self.merged("dev", "## After merge\n\n- x")
        run = self.engine.land(self.delivered())
        step = run.current
        self.engine._follow(run, step, step["then"]["LATER"], "LATER", "")
        self.assertEqual((run.wake_at, run.current["id"]), (1000.0 + 6 * 3600, "after-merge"))
        self.assertIs(self.engine.advance(run), run)
        self.assertEqual(run.phase, "")
        for _ in range(2):
            self.engine._follow(run, step, step["then"]["LATER"], "LATER", "")
        with self.assertRaises(Park):
            self.engine._follow(run, step, step["then"]["LATER"], "LATER", "")

    def test_a_check_that_waits_gives_up_its_checkout_and_gets_a_new_one_to_try_again(self):
        self.merged("dev", "## After merge\n\n- x")
        run = self.engine.land(self.delivered())
        self.engine._prepare(run)
        removed = len(self.tools.removed)
        self.engine._follow(run, run.current, run.current["then"]["LATER"], "LATER", "")
        self.assertEqual((run.worktree, len(self.tools.removed)), ("", removed + 1))
        self.engine.clock = lambda: 1000.0 + 6 * 3600
        run = self.engine.advance(run)
        self.assertTrue(run.worktree)

    def test_after_three_tries_in_preprod_it_waits_for_prod_then_tries_again(self):
        self.merged("dev", "## After merge\n\n- x")
        run = self.engine.land(self.delivered())
        step = run.current
        for _ in range(3):
            self.engine._follow(run, step, step["then"]["LATER"], "LATER", "")
        self.engine.clock = lambda: 1000.0 + 6 * 3600
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.phase, run.wake_at), ("working", "", 1000.0 + 12 * 3600))
        self.tools.reaches = True
        self.engine.clock = lambda: 1000.0 + 12 * 3600
        run = self.engine.advance(run)
        self.assertEqual((run.deployed, run.loops["after-merge"], run.phase), ("prod", 0, "prompted"))

    def test_pr_context_lists_checks_hand_ci_and_every_thread(self):
        run = replace(self.delivered(), branch="workshop/7")
        text = self.engine.pr_context(run, "az runs").read_text(encoding="utf-8")
        for part in ("- build: SUCCESS", "run for workshop/7", "1 open of 2", "### resolved: `a.py:3`", "### OPEN: `a.py:3`", "- copilot: still open", "- ?: /azp run"):
            self.assertIn(part, text)
        self.assertNotIn("CI started by hand", self.engine.pr_context(run).read_text(encoding="utf-8"))

    def test_ci_by_hand_starts_on_the_pushed_head_only(self):
        run = replace(self.delivered(), branch="workshop/7")
        self.engine.run_ci(run, "start it")
        self.assertEqual(self.tools.ci_started, [("start it", "workshop/7")])
        self.tools.behind = 1
        with self.assertRaises(KeyError):
            self.engine.run_ci(run, "start it")
        with self.assertRaises(KeyError):
            self.engine.run_ci(run, "")

    def test_a_check_only_a_person_can_run_waits_on_their_list_without_a_checkout(self):
        self.merged("dev", "## After merge\n\n- x")
        run = replace(self.engine.land(self.delivered()), worktree=str(self.tools.work))
        step = run.current
        self.engine._follow(run, step, step["then"]["PERSON"], "PERSON", "")
        self.assertEqual((run.current["id"], run.current["kind"], run.worktree, run.wake_at), ("after-merge-by-hand", "gate", "", 0.0))
        run = self.engine.advance(run)
        self.assertEqual(run.stands, "wait")
        run = self.engine.approve(run)
        self.assertEqual(run.stands, "finished")

    def test_a_step_waiting_to_try_again_can_be_dropped_or_passed(self):
        self.merged("dev", "## After merge\n\n- x")
        run = self.engine.land(self.delivered())
        step = run.current
        self.engine._follow(run, step, step["then"]["LATER"], "LATER", "")
        self.engine.save(run)
        run = self.engine.accept(run)
        self.assertEqual((run.stands, run.wake_at), ("finished", 0.0))
        run = self.engine.land(self.delivered())
        self.engine._follow(run, run.current, run.current["then"]["LATER"], "LATER", "")
        with self.assertRaises(KeyError):
            self.engine.retry(run)
        moves = list(self.source.moves)
        run = self.engine.drop(run)
        self.assertEqual((run.stands, run.landed, run.worktree, self.source.moves), ("finished", "", "", moves))

    def test_a_merge_still_waiting_for_prod_is_logged_once_across_ticks(self):
        self.merged("dev")
        run = replace(self.delivered(), deployed="preprod", worktree="")  # reached preprod before workshop kept who merged
        self.engine.save(run)
        self.engine.land(run)
        self.engine.land(self.engine.store.load(run.repo, run.key))
        self.assertEqual(len([e for e in self.engine.store.history() if e["type"] == "merged"]), 1)

    def test_a_merged_run_whose_checkout_has_gone_lets_go_of_it(self):
        self.merged("dev")
        run = self.delivered()
        shutil.rmtree(run.worktree)
        with mock.patch.object(self.tools, "head", side_effect=ToolError("git rev-parse failed: no such directory")):
            run = self.engine.land(run)
        self.assertEqual(run.worktree, "")
        self.assertNotIn("kept_worktree", [e["type"] for e in self.engine.store.history()])

    def land_closing_with(self, said):
        self.merged("dev")
        run = self.delivered(pane="w5M:1")
        with mock.patch.object(self.tools, "close_workspace", lambda pane: Tools.close_workspace(self.tools, pane)), \
                mock.patch("workshop.tools.run", side_effect=ToolError(f"herdr workspace failed: {said}")):
            self.engine.land(run)
        return [e for e in self.engine.store.history() if e["type"] in ("tidied", "kept_worktree")]

    def test_a_workspace_already_gone_counts_as_closed(self):
        said = '{"error":{"code":"workspace_not_found","message":"workspace w5M not found"},"id":"cli:workspace:close"}'
        logged = self.land_closing_with(said)
        self.assertEqual((self.tools.removed, [e["type"] for e in logged]), ([self.tools.work], ["tidied"]))

    def test_any_other_herdr_error_on_close_keeps_the_worktree(self):
        logged = self.land_closing_with('{"error":{"code":"server_unavailable"}}')
        self.assertEqual(logged[-1]["type"], "kept_worktree")
        self.assertIn("server_unavailable", logged[-1]["reason"])

    def test_preprod_looks_for_prod_every_half_hour_not_every_tick(self):
        now = [1000.0]
        self.engine.clock = lambda: now[0]
        self.merged("dev")
        run = self.engine.land(self.delivered())
        asked = len(self.tools.asked_reach)
        self.engine.land(self.engine.store.load(run.repo, run.key))
        self.assertEqual(len(self.tools.asked_reach), asked)
        now[0] += 31 * 60
        self.tools.reaches = True
        run = self.engine.land(self.engine.store.load(run.repo, run.key))
        self.assertEqual((len(self.tools.asked_reach), run.deployed), (asked + 1, "prod"))

    def land_with_pr_head(self, head):
        self.merged("main")
        self.tools.pr["headRefOid"] = head
        run = self.engine.land(self.delivered(pane="w5M:1"))
        return run, [(e["type"], e.get("reason", "")) for e in self.engine.store.history() if e["type"] in ("tidied", "kept_worktree")]

    def test_a_checkout_at_the_prs_head_is_tidied(self):
        run, logged = self.land_with_pr_head("one")
        self.assertEqual((run.worktree, self.tools.removed, self.tools.closed_workspaces, logged), ("", [self.tools.work], ["w5M:1"], [("tidied", "")]))

    def test_a_checkout_only_behind_the_prs_head_is_tidied(self):
        self.tools.behind_pr = True
        run, logged = self.land_with_pr_head("updated")
        self.assertEqual((run.worktree, self.tools.removed, self.tools.closed_workspaces, logged), ("", [self.tools.work], ["w5M:1"], [("tidied", "")]))

    def test_a_checkout_with_commits_that_arent_on_the_pr_stays(self):
        run, logged = self.land_with_pr_head("other")
        self.assertEqual((run.worktree, self.tools.removed, logged), (str(self.tools.work), [], [("kept_worktree", "it has commits that aren't on the PR")]))

    def test_a_checkout_behind_the_pr_with_uncommitted_changes_stays(self):
        self.tools.behind_pr = self.tools.remove_fails = True
        run, logged = self.land_with_pr_head("updated")
        self.assertEqual((run.worktree, logged), (str(self.tools.work), [("kept_worktree", "wt: worktree has uncommitted changes")]))

    def test_tidy_removes_a_kept_checkout_once_its_on_the_pr(self):
        run, _ = self.land_with_pr_head("updated")
        with self.assertRaisesRegex(ToolError, "Kept .*: it has commits that aren't on the PR"):
            self.engine.tidy(run)
        self.tools.behind_pr = True
        self.assertIn("Tidied 7", self.engine.tidy(run))
        self.assertEqual((self.engine.store.load("r", "7").worktree, self.tools.removed), ("", [self.tools.work]))

    def test_tidy_clears_a_checkout_removed_by_hand_without_asking_github(self):
        run = self.delivered(pane="w5M:1", agent="a", step_pane="w5M:2", step_agent="b", landed="merged", merged_by="ann")
        shutil.rmtree(run.worktree)
        with mock.patch.object(self.tools, "pr_state", side_effect=ToolError("GitHub is down")):
            self.engine.tidy(run)
        kept = self.engine.store.load("r", "7")
        self.assertEqual((kept.worktree, kept.pane, kept.agent, kept.step_pane, kept.step_agent), ("", "", "", "", ""))
        self.assertEqual((self.tools.removed, self.tools.closed_workspaces), ([], ["w5M:1"]))
        self.assertIn("tidied", [e["type"] for e in self.engine.store.history()])
        self.assertEqual(self.engine.tidy(kept), "7 has no worktree left to tidy.")

    def test_tidy_clears_a_dropped_run_removed_by_hand(self):
        run = self.delivered(pane="w5M:1", landed="dropped")
        shutil.rmtree(run.worktree)
        self.engine.tidy(run)
        kept = self.engine.store.load("r", "7")
        self.assertEqual((kept.worktree, kept.pane, self.tools.removed), ("", "", []))
        self.assertIn("tidied", [e["type"] for e in self.engine.store.history()])
        self.assertEqual(self.engine.tidy(kept), "7 has no worktree left to tidy.")

    def test_tidy_takes_a_clean_dropped_run_and_says_why_it_keeps_another(self):
        run = replace(self.delivered(landed="dropped"), pr="")
        with self.assertRaisesRegex(ToolError, "Kept .*: .*1 commit that isn't on dev or in a merged PR"):
            self.engine.tidy(run)
        self.assertEqual(self.tools.removed, [])
        self.tools.ahead_count = 0
        self.assertIn("Tidied 7", self.engine.tidy(run))
        self.assertEqual((run.worktree, self.tools.removed), ("", [self.tools.work]))

    def test_tidy_retries_a_dropped_prepare_or_sweep(self):
        self.tools.ahead_count = 0
        for fields in ({"preparing": True}, {"sweeping": "deps"}):
            with self.subTest(**fields):
                self.assertIn("Tidied 7", self.engine.tidy(replace(self.delivered(landed="dropped"), pr="", **fields)))
        self.assertEqual(self.tools.removed, [self.tools.work] * 2)

    def test_tidy_leaves_a_checkout_that_may_still_be_needed(self):
        for fields, why in (
            ({"stands": "working"}, "not done"),
            ({"stands": "stop"}, "not done"),
            ({"opened": False}, "waiting for you"),
            ({}, "still in review"),
        ):
            run = replace(self.delivered(), **fields)
            with self.subTest(why), self.assertRaisesRegex(ToolError, why):
                self.engine.tidy(run)
        self.assertEqual(self.tools.removed, [])

    def test_tidy_leaves_a_checkout_another_run_shares(self):
        run = self.delivered(landed="merged")
        self.engine.store.save(replace(run, key="fix-7"))
        with self.assertRaisesRegex(ToolError, "shares its worktree with r/fix-7"):
            self.engine.tidy(run)
        self.assertEqual(self.tools.removed, [])

    def test_preprod_is_told_once(self):
        self.merged("dev")
        run = self.engine.land(self.delivered())
        self.engine.land(run)
        self.assertEqual(self.source.moves, ["preprod"])

    def test_a_feature_branch_is_no_environment(self):
        self.merged("feature/x")
        run = self.engine.land(self.delivered())
        self.assertEqual((run.landed, run.deployed), ("merged", ""))

    def test_a_repo_can_name_its_own_branches(self):
        self.merged("trunk")
        run = self.engine.land(self.delivered(environments={"trunk": "prod"}))
        self.assertEqual(run.deployed, "prod")

    def test_a_review_never_deploys(self):
        self.merged("main")
        run = self.engine.land(self.delivered(reviewing=True))
        self.assertEqual((run.landed, run.deployed), ("merged", ""))

    def test_release_steps_on_the_pr_wait_for_you_at_prod(self):
        self.merged("main", "What changed\n\n## Release steps\n\n- Refresh the data\n\n## Other\n\nx")
        run = self.engine.land(self.delivered())
        self.assertEqual((run.stands, run.landed, run.deployed, run.current["id"]), ("wait", "", "prod", "release"))
        self.assertIn("Refresh the data", (self.engine.store.files(run) / "release.md").read_text())
        self.assertNotIn("merged", self.source.moves)
        self.assertIn("They're done", self.engine.next_action(run))

    def test_release_steps_of_none_arent_steps(self):
        for said in ("None.", "- None", "N/A"):
            self.merged("main", f"## Release steps\n\n{said}\n")
            run = self.engine.land(self.delivered())
            self.assertEqual((run.landed, run.deployed), ("merged", "prod"), said)

    def test_release_steps_in_the_design_count_too(self):
        self.merged("main")
        self.source.get = lambda key: WorkItem(key, "T", "## Design\n\n### Release steps\n\n- Run the backfill\n\n## Original ticket\n")
        run = self.engine.land(self.delivered())
        self.assertIn("Run the backfill", (self.engine.store.files(run) / "release.md").read_text())

    def test_a_green_fix_takes_its_prs_state_once_it_merges_or_closes(self):
        for state in ("MERGED", "CLOSED"):
            run = replace(self.delivered(), key="ci-7", fixing=True, landed="green")
            self.tools.pr = {"state": "OPEN"}
            self.assertEqual(self.engine.follow_green(run).label, "green")
            self.tools.pr = {"state": state}
            self.assertEqual(self.engine.follow_green(run).label, state.lower())
            self.assertEqual(self.engine.store.load("r", "ci-7").landed, state.lower())

    def test_waiting_on_data_leaves_needs_you_and_keeps_the_work_item_open(self):
        self.merged("main", "## Release steps\n\n- Run the backfill\n")
        run = self.engine.land(self.delivered())
        self.assertIn(("Waiting on data", "approve", "Waiting on data"), self.engine.choices(run)[0])
        run = self.engine.wait_on_data(run)
        check_work_items(self.engine)  # what each tick does
        run = self.engine.store.load("r", "7")
        self.assertEqual((run.stands, run.landed, run.current["id"], heading(run), doing(run)), ("wait", "", "release", "With people", "waiting"))
        self.assertNotIn("merged", self.source.moves)
        self.assertEqual(full_pile([run], [], 1), "")
        self.assertTrue(self.engine.facts(run)["report"].endswith("release.md"))
        self.assertNotIn("Waiting on data", [label for label, _, _ in self.engine.choices(run)[0]])

    def test_a_go_after_waiting_on_data_ends_it(self):
        self.merged("main", "## Release steps\n\n- Run the backfill\n")
        run = self.engine.approve(self.engine.wait_on_data(self.engine.land(self.delivered())))
        self.assertEqual((run.stands, run.landed, run.on_data, self.source.moves[-1]), ("finished", "merged", False, "merged"))

    def test_a_no_after_waiting_on_data_needs_you_again(self):
        self.merged("main", "## Release steps\n\n- Run the backfill\n")
        run = self.engine.reject(self.engine.wait_on_data(self.engine.land(self.delivered())), "The backfill failed")
        self.assertEqual((run.stands, run.on_data, heading(run)), ("stop", False, "Needs you"))

    def test_only_steps_after_the_merge_can_wait_on_data(self):
        run = replace(self.delivered(), stands="wait", pipeline={"steps": [{"id": "approve", "kind": "gate", "report": "plan"}]}, step=0)
        self.assertEqual([label for label, _, _ in self.engine.choices(run)[0]], ["Accept it"])
        with self.assertRaisesRegex(KeyError, "isn't at release steps"):
            self.engine.wait_on_data(run)

    def test_your_go_on_the_steps_ends_it(self):
        self.merged("main", "## Release steps\n\n- Refresh the data\n")
        run = self.engine.approve(self.engine.land(self.delivered()))
        self.assertEqual((run.stands, run.landed, run.label, self.source.moves[-1]), ("finished", "merged", "in prod", "merged"))
        self.assertFalse([r for r in self.source.reports if "Draft PR" in r])

    def test_a_step_that_went_wrong_at_release_can_come_back(self):
        self.merged("main", "## Release steps\n\n- Refresh the data\n")
        run = self.engine.reject(self.engine.land(self.delivered()), "The refresh failed")
        self.assertEqual(run.stands, "stop")
        self.assertEqual(self.engine.retry(run).stands, "wait")
        self.assertEqual(self.engine.approve(run).landed, "merged")

    def test_a_tick_leaves_a_release_gate_alone(self):
        self.merged("main", "## Release steps\n\n- Refresh the data\n")
        run = self.engine.land(self.delivered())
        self.assertEqual(self.engine.advance(run).stands, "wait")

if __name__ == "__main__":
    unittest.main()
