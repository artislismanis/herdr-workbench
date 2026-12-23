"""The hourly look at worktrees whose ticket is closed: features/leftovers.md. Real git, with stand-ins for herdr and tickets."""

import isolation  # noqa: F401
import functools
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_engine_dropping as dropping  # noqa: E402
from test_engine_dropping import PR, git  # noqa: E402
from workshop import system, tick  # noqa: E402
from workshop.engine_base import Park, _sorts_findings  # noqa: E402
from workshop.features import leftovers  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.tools import Tools  # noqa: E402

# As the real wt: it deletes a branch it counts as merged, unless told not to.
WT = """#!/bin/sh
for last; do :; done
branch=$(git -C "$last" branch --show-current)
git -C "$5" worktree remove "$last" || exit 1
case " $* " in *" --no-delete-branch "*) ;; *) git -C "$5" branch -q -d "$branch" ;; esac
"""


class RealGit(dropping.RealGit):
    contains, reset_onto, fork_point, snapshot = Tools.contains, Tools.reset_onto, Tools.fork_point, Tools.snapshot

    def processes_in(self, work, panes=()):
        return [one for one in system.working_in(work, set()) if "can't be read" not in one]  # those are the machine's, and have a test of their own

    def worktree(self, repo, branch, base):
        git(repo, "worktree", "add", "-q", *([] if self.has_branch(repo, branch) else ["-b", branch]), str(self.work), *([branch] if self.has_branch(repo, branch) else [f"origin/{base}"]))
        return self.work


class ClosedTickets(dropping.OnRealGit):
    TOOLS = RealGit
    locals().update(dict.fromkeys((name for name in dir(dropping.OnRealGit) if name.startswith("test_"))))  # its tests run in their own file

    def setUp(self):
        super().setUp()
        (self.root / "bin" / "wt").write_text(WT)
        self.now, self.source.is_closed = 10_000.0, True
        self.engine.clock = lambda: self.now
        self.cfg = {"repos": {"r": {"path": str(self.repo), "source": "github"}}}

    def look(self):
        """One tick's part in it, an hour on."""
        self.now += leftovers.EVERY
        tick.ask_lead(self.engine, self.cfg)

    def went(self, kind):
        return [e["path"] for e in self.engine.store.history() if e["type"] == kind]

    def process_in(self, folder):
        folder.mkdir(exist_ok=True)
        held = subprocess.Popen(["sleep", "60"], cwd=folder)
        self.addCleanup(held.wait)
        self.addCleanup(held.kill)
        return held

    def run_7(self, **fields):
        return self.stopped(repo_path=str(self.repo), **fields)

    def left(self):
        return self.engine.store.load("r", "7")

    def test_the_worktree_goes_and_the_branch_stays_even_where_wt_counts_it_as_merged(self):
        merged = {"status": "done", "merged_by": "ann", "landed": "merged", "pr": PR}
        for fields in ({}, {"status": "waiting"}, {"status": "done", "landed": "dropped"}, merged):
            with self.subTest(fields):
                self.tools.pr = {"state": "MERGED", "headRefOid": git(self.repo, "rev-parse", "main")}
                if not self.work.exists():
                    git(self.repo, "worktree", "add", "-q", str(self.work), "workshop/7")
                self.run_7(**fields)
                self.look()
                run = self.left()
                self.assertEqual((self.work.exists(), run.worktree, run.status, run.landed), (False, "", "done", fields.get("landed", "dropped")))
                self.assertTrue(git(self.repo, "branch", "--list", "workshop/7"))
                self.assertEqual(self.went("tidied")[-1], str(self.work))

    @unittest.skipUnless(shutil.which("wt"), "needs the real wt")
    def test_the_real_wt_keeps_the_branch_too(self):
        (self.root / "bin" / "wt").unlink()
        self.run_7()
        self.look()
        self.assertEqual((self.work.exists(), bool(git(self.repo, "branch", "--list", "workshop/7"))), (False, True))

    def ended(self, **fields):
        self.run_7(**fields)
        self.look()
        self.assertFalse(self.work.exists())
        self.source.is_closed = False
        return self.left()

    def start(self, base="main", **how):
        return self.engine.start("r", "7", self.repo, base, load("ticket"), self.source, restart=True, **how)

    def test_the_log_and_the_ticket_say_a_stopped_run_ended_as_its_ticket_closed(self):
        self.ended()
        self.assertEqual([e["reason"] for e in self.engine.store.history() if e["type"] == "dropped"], ["The ticket was closed."])
        self.assertIn("Dropped. The ticket was closed.", self.source.reports[-1])

    def test_a_retry_changes_nothing_and_names_the_start_that_then_works(self):
        head = self.commit("a")
        run = self.ended()
        before = self.engine.store.path("r", "7").read_text()
        for command in (self.engine.retry, self.engine.accept, self.engine.drop):
            with self.subTest(command.__name__), self.assertRaisesRegex(KeyError, "its ticket was closed.*`workshop start r 7 --restart`"):
                command(run)
        self.assertEqual((self.engine.store.path("r", "7").read_text(), self.work.exists()), (before, False))
        run = self.start()
        self.assertEqual((run.status, run.worktree, git(self.work, "rev-parse", "HEAD")), ("running", str(self.work), head))

    def test_status_names_the_branch_while_it_holds_commits_that_arent_merged(self):
        line = "kept     r/7 workshop/7: it has commits that aren't merged"
        for fields in ({}, {"status": "done", "landed": "dropped"}):
            with self.subTest(fields):
                self.source.is_closed = True
                if not self.work.exists():
                    git(self.repo, "worktree", "add", "-q", str(self.work), "workshop/7")
                self.commit(f"a{len(fields)}")
                self.ended(**fields)
                self.assertIn(line, self.status())
                git(self.repo, "push", "-q", "origin", "workshop/7:main")
                self.assertNotIn(line, self.status())

    def test_status_names_no_branch_whose_pr_was_squashed_and_none_with_no_work(self):
        self.ended()
        self.assertNotIn("workshop/7", self.status())
        git(self.repo, "worktree", "add", "-q", str(self.work), "workshop/7")
        self.source.is_closed, self.tools.pr = True, {"state": "MERGED", "headRefOid": self.commit("a")}
        self.ended(status="done", landed="merged", merged_by="ann", pr=PR)
        self.assertNotIn("workshop/7", self.status())

    def test_a_ticket_opened_again_during_the_tick_keeps_its_run_and_its_worktree(self):
        run, asked = self.run_7(), iter([True, False])
        with mock.patch.object(self.source, "closed", side_effect=lambda key: next(asked)):
            self.look()
        self.assertEqual((self.work.exists(), self.left().status, self.engine.kept_why(run)), (True, "parked", ""))

    def test_a_run_stopped_after_its_merge_keeps_its_work_left_to_do(self):
        """The merge closes the ticket, so a closed one says nothing there."""
        self.tools.pr = {"state": "MERGED", "headRefOid": git(self.work, "rev-parse", "HEAD")}
        for fields, why in (({"status": "waiting", "merged_by": "ann"}, ""), ({"status": "parked"}, "its PR has merged, and the run has still to land")):
            with self.subTest(fields):
                self.run_7(pr=PR, **fields)
                self.look()
                self.assertEqual((self.work.exists(), self.left().status, self.engine.kept_why(self.left())), (True, fields["status"], why))

    def test_a_start_makes_a_branch_with_no_work_afresh_on_the_base(self):
        self.ended()
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "newer")
        git(self.repo, "push", "-q", "origin", "main")
        self.start()
        self.assertEqual(git(self.work, "rev-parse", "HEAD"), git(self.repo, "rev-parse", "main"))

    def test_a_start_leaves_a_branch_with_no_work_that_is_checked_out_elsewhere(self):
        self.ended()
        git(self.repo, "checkout", "-q", "workshop/7")
        with self.assertRaisesRegex(Park, "checked out in"):
            self.start()
        self.assertEqual((self.source.claimed, self.left().status), ([], "done"))

    def restart_off_5(self, own, *onto):
        """A run stacked on 5 ends as its ticket closes. The ticket opens again, and the run starts on top of 6, or of what `onto` says."""
        self.commit("parent5")
        git(self.work, "push", "-q", "origin", "HEAD:workshop/5")
        five = git(self.work, "rev-parse", "HEAD")
        if own:
            self.commit("mine")
        git(self.repo, "switch", "-q", "-c", "six")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "parent6")
        git(self.repo, "push", "-q", "origin", "six:workshop/6")
        self.ended(base="workshop/5", below="5", below_head=five)
        base, below = onto or ("workshop/6", "6")
        return self.start(base, below=below)

    def test_a_start_onto_a_new_pr_below_never_takes_the_old_one_along(self):
        with self.assertRaisesRegex(Park, "commits of its own on workshop/5, so it can't move onto workshop/6 for 6"):
            self.restart_off_5(own=True)
        self.assertTrue(git(self.repo, "branch", "--list", "workshop/7"))

    def test_a_start_on_the_base_never_takes_the_pr_it_sat_on_along(self):
        with self.assertRaisesRegex(Park, "commits of its own on workshop/5, so it can't move onto main, with no PR below it. Rename the branch"):
            self.restart_off_5(True, "main", "")
        self.assertEqual((self.source.claimed, self.left().status), ([], "done"))
        git(self.repo, "branch", "-m", "workshop/7", "kept-7")
        self.start()
        self.assertEqual(git(self.work, "rev-parse", "HEAD"), git(self.repo, "rev-parse", "origin/main"))

    def test_a_start_on_the_base_moves_a_branch_with_no_work_off_the_pr_it_sat_on(self):
        self.restart_off_5(False, "main", "")
        self.assertEqual(git(self.work, "rev-parse", "HEAD"), git(self.repo, "rev-parse", "origin/main"))

    def test_a_start_onto_a_new_pr_below_moves_a_branch_with_no_work(self):
        self.restart_off_5(own=False)
        self.assertEqual(git(self.work, "rev-parse", "HEAD"), git(self.repo, "rev-parse", "origin/workshop/6"))

    def test_a_second_tick_inside_the_hour_reads_no_ticket(self):
        self.source.is_closed = False
        self.run_7()
        self.look()
        self.now += leftovers.EVERY - 1
        tick.ask_lead(self.engine, self.cfg)
        self.assertEqual((self.source.closed_asked, self.work.exists()), (1, True))

    def test_what_keeps_it_is_said_once_and_closes_no_agent(self):
        def edit():
            (self.work / "note.txt").write_text("mine")

        def detached():
            git(self.work, "checkout", "-q", "--detach")
            self.commit("lone")
            git(self.work, "checkout", "-q", "workshop/7")

        for why, fields, spoil in (
            ("PR is still open", {"pr": PR}, lambda: None),
            ("the proof's base files", {"proof_laid": True}, lambda: None),
            ("a process still runs in it", {}, lambda: self.process_in(self.work / "sub")),
            ("found nowhere else", {}, detached),
            ("uncommitted or untracked", {}, edit),
        ):
            with self.subTest(why):
                self.run_7(**fields)
                self.tools.pr = {"state": "OPEN", "headRefOid": "x"}
                spoil()
                self.look()
                self.look()
                self.assertTrue(self.work.exists())
                self.assertIn(why, self.engine.kept_why(self.left()))
                self.assertEqual(sum(why in e["reason"] for e in self.engine.store.history() if e["type"] == "kept_worktree"), 1)
                self.assertEqual(self.tools.closed_workspaces, [])
        self.assertIn(f"kept     r/7 {self.work}: it has uncommitted", self.status())

    def test_a_refused_removal_or_a_failed_look_at_the_panes_leaves_the_run_as_it_is_and_is_said_once(self):
        self.run_7(step_pane="w5:2")
        for call in ("remove_worktree", "panes_beside"):
            before = self.left()
            with self.subTest(call), mock.patch.object(self.tools, call, side_effect=ToolError(f"{call} says no")):
                for _ in range(3):
                    self.look()
                self.assertEqual([e["reason"] for e in self.engine.store.history() if e["type"] == "kept_worktree"][-2:].count(f"{call} says no"), 1)
                self.assertEqual((self.left(), self.work.exists(), self.engine.kept_why(self.left())), (before, True, f"{call} says no"))
        self.assertEqual((self.source.reports, self.tools.closed, [e for e in self.engine.store.history() if e["type"] == "dropped"]), ([], [], []))
        self.look()
        self.assertEqual((self.work.exists(), self.left().landed), (False, "dropped"))

    def test_the_findings_of_a_review_that_stopped_partway_are_closed_with_the_run(self):
        run = self.run_7()
        run.step = next(at for at, step in enumerate(run.pipeline["steps"]) if _sorts_findings(step))
        self.engine.store.save(run)
        self.engine._report(run, run.current).write_text("## Findings\n\n### F1 blocking: wrong\n\nVERDICT: CHANGES_NEEDED\n")
        self.look()
        self.assertEqual((self.work.exists(), [e["id"] for e in self.engine.store.history() if e["type"] == "finding"]), (False, ["F1"]))
        self.assertEqual([e["reason"] for e in self.engine.store.history() if e["type"] == "check_failed"], [])

    def test_a_run_that_cant_be_ended_leaves_the_others_to_go_and_a_drop_still_ends_it(self):
        self.run_7()
        self.stopped(key="8", repo_path=str(self.repo), worktree=str(self.root / "eight"), branch="workshop/8", pane="")
        git(self.repo, "worktree", "add", "-q", "-b", "workshop/8", str(self.root / "eight"))
        real = self.engine._post
        with mock.patch.object(self.engine, "_post", side_effect=lambda run, *said: real(run, *said) if run.key == "8" else (_ for _ in ()).throw(ToolError("no comment"))):
            self.look()
        self.assertEqual((self.work.exists(), self.left().status, (self.root / "eight").exists()), (False, "parked", False))
        self.assertIn("leftovers: no comment", [e.get("reason") for e in self.engine.store.history() if e["type"] == "check_failed"])
        self.engine.drop(self.left())
        self.assertEqual((self.left().landed, self.left().worktree, bool(git(self.repo, "branch", "--list", "workshop/7"))), ("dropped", "", True))

    def test_a_line_from_before_the_run_stopped_again_is_old(self):
        (self.work / "note.txt").write_text("mine")
        self.run_7()
        self.look()
        run = self.left()
        self.assertIn("uncommitted", self.engine.kept_why(run))
        self.engine.store.event(run, "answered")
        self.engine._wait(run, "Which one?")
        self.assertEqual(self.engine.kept_why(run), "")

    def test_a_commit_that_only_the_pr_has_is_safe(self):
        git(self.work, "checkout", "-q", "--detach")
        head = self.commit("a")
        git(self.work, "push", "-q", "origin", "HEAD:refs/pull/9/head")
        git(self.work, "checkout", "-q", "workshop/7")
        self.tools.pr = {"state": "CLOSED", "headRefOid": head}
        self.run_7()
        self.look()
        self.assertTrue(self.work.exists())
        self.run_7(pr=PR)
        self.look()
        self.assertFalse(self.work.exists())

    def test_the_scratchpads_of_its_agents_stay(self):
        """One can hold a test copy with a commit on no branch and a process at work, which nothing has looked for."""
        pad = self.root / "pad"
        git(self.repo, "worktree", "add", "-q", "--detach", str(pad / "copy"))
        git(pad / "copy", "commit", "-q", "--allow-empty", "-m", "lone")
        held = self.process_in(pad / "copy")
        with mock.patch.object(self.tools, "scratchpads", return_value=[str(pad)]), mock.patch.object(self.tools, "scratchpads_in_use", return_value=set()), mock.patch.object(self.tools, "remove_scratchpad", side_effect=shutil.rmtree):
            for fields in ({}, {"status": "done", "landed": "dropped"}):
                with self.subTest(fields):
                    if not self.work.exists():
                        git(self.repo, "worktree", "add", "-q", str(self.work), "workshop/7")
                    self.run_7(**fields)
                    self.look()
                    self.assertEqual((self.work.exists(), (pad / "copy").is_dir(), held.poll()), (False, True, None))

    def test_a_workspace_with_another_pane_in_it_stays_and_the_panes_of_the_run_go(self):
        self.tools.beside = True
        self.run_7(step_pane="w5:2", talk_pane="w5:3")
        self.look()
        self.assertEqual((self.work.exists(), self.tools.closed, self.tools.closed_workspaces), (False, ["w5:2", "w5:1"], []))

    def test_only_a_pane_that_isnt_named_is_beside_them(self):
        def panes(*ids):
            return mock.patch("workshop.tools.run_json", return_value={"result": {"panes": [{"pane_id": one} for one in ids]}})

        for ids, beside in ((("w5:1", "w5:2"), False), (("w5:1", "w5:2", "w5:3"), True)):
            with self.subTest(ids), panes(*ids):
                self.assertEqual(Tools().panes_beside(["w5:2", "w5:1"]), beside)
        with mock.patch("workshop.tools.run_json", side_effect=ToolError("herdr: workspace_not_found")):
            self.assertFalse(Tools().panes_beside(["w5:1"]))
        with mock.patch("workshop.tools.run_json", side_effect=ToolError("no answer")), self.assertRaises(ToolError):
            Tools().panes_beside(["w5:1"])

    def test_a_run_at_work_a_shared_worktree_and_a_failed_check_are_left_alone(self):
        self.tools.at_work = {"w5:1"}
        self.run_7()
        self.look()
        self.tools.at_work = set()
        self.run_7(status="running")
        self.look()
        self.run_7()
        self.stopped(key="8", repo_path=str(self.repo), status="running")
        self.look()
        (self.engine.store.root / "runs" / "r--8.json").unlink()
        with mock.patch.object(self.tools, "processes_in", side_effect=ToolError("no answer")):
            self.look()
        self.assertTrue(self.work.exists())
        self.look()
        self.assertFalse(self.work.exists())

    def test_only_the_shell_of_the_pane_and_its_agent_are_spared(self):
        (shell, agent, started), proc = (41, 42, 43), self.root / "proc"
        (proc / "self").mkdir(parents=True)
        for pid in (shell, agent, started):
            (proc / str(pid)).mkdir()
            (proc / str(pid) / "cwd").symlink_to(self.work)
            (proc / str(pid) / "comm").write_text("claude\n")
        front = [{"pid": agent, "name": "claude"}, {"pid": started, "name": "claude"}]
        said = {"result": {"process_info": {"shell_pid": shell, "foreground_process_group_id": agent, "foreground_processes": front}}}
        looked = functools.partial(system.working_in, proc=proc)
        with mock.patch("workshop.tools.run_json", return_value=said), mock.patch.object(Tools, "pane_exists", return_value=True), mock.patch.object(system, "working_in", looked):
            self.assertEqual(Tools().processes_in(self.work, ["w5:1"]), [f"{started} claude"])

    def test_a_process_of_yours_that_hides_its_folder_counts_and_the_manager_of_your_login_doesnt(self):
        me, proc = os.getuid(), self.root / "proc"
        (proc / "self").mkdir(parents=True)
        for pid, name, uid, group in ((41, "ssh-agent", me, "/x.scope"), (42, "(sd-pam)", me, f"/user.slice/user@{me}.service/init.scope"), (43, "theirs", me + 1, "/x.scope")):
            (proc / str(pid)).mkdir()
            (proc / str(pid) / "status").write_text(f"Name:\t{name}\nUid:\t{uid}\t{uid}\t{uid}\t{uid}\n")
            (proc / str(pid) / "cgroup").write_text(f"0::{group}\n")
        with mock.patch("workshop.system.os.readlink", side_effect=PermissionError):
            self.assertEqual(system.working_in(self.work, set(), proc), ["41 ssh-agent, whose folder can't be read"])
            self.assertEqual(system.working_in(self.work, {41}, proc), [])


if __name__ == "__main__":
    unittest.main()
