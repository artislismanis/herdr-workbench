"""The hourly look at worktrees whose ticket is closed: features/leftovers.md. Real git, with stand-ins for herdr and tickets."""

import isolation  # noqa: F401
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
from workshop.features import leftovers  # noqa: E402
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
    def processes_in(self, work, panes=()):
        return system.working_in(work, set())

    def worktree(self, repo, branch, base):
        git(repo, "worktree", "add", "-q", str(self.work), branch)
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
                self.run_7(phase="prompted", **fields)
                self.look()
                self.assertEqual((self.work.exists(), self.left().worktree, self.left().phase), (False, "", ""))
                self.assertTrue(git(self.repo, "branch", "--list", "workshop/7"))
                self.assertEqual(self.went("tidied")[-1], str(self.work))

    @unittest.skipUnless(shutil.which("wt"), "needs the real wt")
    def test_the_real_wt_keeps_the_branch_too(self):
        (self.root / "bin" / "wt").unlink()
        self.run_7()
        self.look()
        self.assertEqual((self.work.exists(), bool(git(self.repo, "branch", "--list", "workshop/7"))), (False, True))

    def test_a_commit_that_isnt_merged_stays_on_the_branch_and_a_retry_brings_it_back(self):
        head = self.commit("a")
        self.run_7()
        self.look()
        self.assertFalse(self.work.exists())
        self.source.is_closed = False
        run = self.engine.retry(self.left())
        self.assertEqual((run.worktree, git(self.work, "rev-parse", "HEAD")), (str(self.work), head))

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
        shell, agent, started = (self.process_in(self.work).pid for _ in range(3))
        front = [{"pid": agent, "name": "claude"}, {"pid": started, "name": "claude"}]
        said = {"result": {"process_info": {"shell_pid": shell, "foreground_process_group_id": agent, "foreground_processes": front}}}
        with mock.patch("workshop.tools.run_json", return_value=said), mock.patch.object(Tools, "pane_exists", return_value=True):
            self.assertEqual([line.split()[0] for line in Tools().processes_in(self.work, ["w5:1"])], [str(started)])


if __name__ == "__main__":
    unittest.main()
