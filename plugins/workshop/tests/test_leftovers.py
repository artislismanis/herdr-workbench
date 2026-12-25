"""The hourly look at what agents left behind: features/leftovers.md. Real git, with stand-ins for herdr, work items and transcripts."""

import isolation  # noqa: F401
import contextlib
import functools
import io
import json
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
from workshop import launch, system, tick, transcripts  # noqa: E402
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


class World(dropping.OnRealGit):
    TOOLS = RealGit
    locals().update(dict.fromkeys((name for name in dir(dropping.OnRealGit) if name.startswith("test_"))))  # its tests run in their own file

    def setUp(self):
        super().setUp()
        (self.root / "bin" / "wt").write_text(WT)
        self.now, self.source.is_closed = 10_000.0, True
        self.engine.clock = lambda: self.now
        self.cfg = {"repos": {"r": {"path": str(self.repo), "source": "github"}}}
        for patch in (mock.patch.dict(os.environ, {"HOME": str(self.root), "CLAUDE_CONFIG_DIR": str(self.root / "claude"), "CLAUDE_CODE_SESSION_ID": "s1"}), mock.patch.object(leftovers, "make_source", return_value=self.source)):
            patch.start()
            self.addCleanup(patch.stop)

    def look(self):
        """One tick's part in it, an hour on."""
        self.now += leftovers.EVERY
        tick.ask_lead(self.engine, self.cfg)

    def went(self, kind):
        return [e["path"] for e in self.engine.store.history() if e.get("held_as", e["type"]) == kind]

    def process_in(self, folder):
        folder.mkdir(exist_ok=True)
        held = subprocess.Popen(["sleep", "60"], cwd=folder)
        self.addCleanup(held.wait)
        self.addCleanup(held.kill)
        return held


class ClosedWorkItems(World):
    def run_7(self, **fields):
        return self.stopped(repo_path=str(self.repo), **fields)

    def left(self):
        return self.engine.store.load("r", "7")

    def test_the_worktree_goes_and_the_branch_stays_even_where_wt_counts_it_as_merged(self):
        merged = {"stands": "finished", "merged_by": "ann", "landed": "merged", "pr": PR}
        for fields in ({}, {"stands": "wait"}, {"stands": "finished", "landed": "dropped"}, merged):
            with self.subTest(fields):
                self.tools.pr = {"state": "MERGED", "headRefOid": git(self.repo, "rev-parse", "main")}
                if not self.work.exists():
                    git(self.repo, "worktree", "add", "-q", str(self.work), "workshop/7")
                self.run_7(**fields)
                self.look()
                run = self.left()
                self.assertEqual((self.work.exists(), run.worktree, run.stands, run.landed), (False, "", "finished", fields.get("landed", "dropped")))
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

    def test_the_log_and_the_work_item_say_a_stopped_run_ended_as_its_work_item_closed(self):
        self.ended()
        self.assertEqual([e["reason"] for e in self.engine.store.history() if e["type"] == "dropped"], ["The work item was closed."])
        self.assertIn("Dropped. The work item was closed.", self.source.reports[-1])

    def test_a_retry_changes_nothing_and_names_the_start_that_then_works(self):
        head = self.commit("a")
        run = self.ended()
        before = self.engine.store.path("r", "7").read_text()
        for command in (self.engine.retry, self.engine.accept, self.engine.drop):
            with self.subTest(command.__name__), self.assertRaisesRegex(KeyError, "its work item was closed.*`workshop start r 7 --restart`"):
                command(run)
        self.assertEqual((self.engine.store.path("r", "7").read_text(), self.work.exists()), (before, False))
        run = self.start()
        self.assertEqual((run.stands, run.worktree, git(self.work, "rev-parse", "HEAD")), ("working", str(self.work), head))

    def test_status_names_the_branch_while_it_holds_commits_that_arent_merged(self):
        line = "kept     r/7 workshop/7: it has commits that aren't merged"
        for fields in ({}, {"state": "finished", "landed": "dropped"}):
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
        self.ended(stands="finished", landed="merged", merged_by="ann", pr=PR)
        self.assertNotIn("workshop/7", self.status())

    def test_a_work_item_opened_again_during_the_tick_keeps_its_run_and_its_worktree(self):
        run, asked = self.run_7(), iter([True, False])
        with mock.patch.object(self.source, "closed", side_effect=lambda key: next(asked)):
            self.look()
        self.assertEqual((self.work.exists(), self.left().stands, self.engine.kept_why(run)), (True, "stop", ""))

    def test_a_run_stopped_after_its_merge_keeps_its_work_left_to_do(self):
        """The merge closes the work item, so a closed one says nothing there."""
        self.tools.pr = {"state": "MERGED", "headRefOid": git(self.work, "rev-parse", "HEAD")}
        for fields, why in (({"stands": "wait", "merged_by": "ann"}, ""), ({"stands": "stop"}, "its PR has merged, and the run has still to land")):
            with self.subTest(fields):
                self.run_7(pr=PR, **fields)
                self.look()
                self.assertEqual((self.work.exists(), self.left().stands, self.engine.kept_why(self.left())), (True, fields["stands"], why))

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
        self.assertEqual((self.source.claimed, self.left().stands), ([], "finished"))

    def restart_off_5(self, own, *onto):
        """A run stacked on 5 ends as its work item closes. The work item opens again, and the run starts on top of 6, or of what `onto` says."""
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
        self.assertEqual((self.source.claimed, self.left().stands), ([], "finished"))
        git(self.repo, "branch", "-m", "workshop/7", "kept-7")
        self.start()
        self.assertEqual(git(self.work, "rev-parse", "HEAD"), git(self.repo, "rev-parse", "origin/main"))

    def test_a_start_on_the_base_moves_a_branch_with_no_work_off_the_pr_it_sat_on(self):
        self.restart_off_5(False, "main", "")
        self.assertEqual(git(self.work, "rev-parse", "HEAD"), git(self.repo, "rev-parse", "origin/main"))

    def test_a_start_onto_a_new_pr_below_moves_a_branch_with_no_work(self):
        self.restart_off_5(own=False)
        self.assertEqual(git(self.work, "rev-parse", "HEAD"), git(self.repo, "rev-parse", "origin/workshop/6"))

    def test_a_second_tick_inside_the_hour_reads_no_work_item(self):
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
        self.assertEqual((self.work.exists(), self.left().stands, (self.root / "eight").exists()), (False, "stop", False))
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
        self.engine._wait(run, "Which one?", "question")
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
            for fields in ({}, {"state": "finished", "landed": "dropped"}):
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
        self.run_7(stands="working")
        self.look()
        self.run_7()
        self.stopped(key="8", repo_path=str(self.repo), stands="working")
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


class TestCopies(World):
    """The copies of a session `s1`, on work item r/7 unless a test says otherwise."""

    def copy(self, commit="main", folder=None, key="7"):
        with contextlib.chdir(folder or self.root):
            return leftovers.make(self.cfg, ["test-copy", f"r/{key}", commit, "merge checker"])

    def session(self, copy, running=False, helper="", ends=(), last="10:00:00", inline=False):
        """The transcript of the call that made this copy, by the session or a helper in it, and the record of the session."""
        def at(time):
            return f"2026-12-23T{time}Z"

        call = {"type": "assistant", "timestamp": at("09:00:00"), "message": {"content": [{"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "C=$(workshop test-copy r/7 main me)"}}]}}
        result = {"type": "user", "timestamp": at(last), "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": f"Made the test copy {copy}"}]}}
        told = [{"type": "user", "timestamp": at(end), "toolUseResult": {"status": "completed", "agentId": helper}} if inline else {"type": "queue-operation", "operation": "enqueue", "timestamp": at(end), "content": f"<task-notification>\n<task-id>{helper}</task-id>"} for end in ends]
        home = self.root / "claude" / "projects" / "p"
        for path, lines in ((home / "s1.jsonl", told if helper else [call, result]), (home / "s1" / "subagents" / f"agent-{helper}.jsonl", [call, result] if helper else [])):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("\n".join(map(json.dumps, lines)))
        record = self.root / "claude" / "sessions" / "1.json"
        record.parent.mkdir(exist_ok=True)
        record.write_text(json.dumps({"pid": os.getpid() if running else 2**30, "procStart": transcripts.started(os.getpid()), "sessionId": "s1", "cwd": "/"}))

    def assert_stays(self, copy, why):
        self.look()
        self.assertTrue(copy.is_dir())
        self.assertIn(why, leftovers.kept(self.engine.store).get(str(copy), ""))

    def assert_goes(self, copy):
        self.look()
        self.assertEqual((copy.exists(), leftovers.note_of(copy).exists()), (False, False))
        self.assertEqual(self.went("copy_removed")[-1], str(copy))
        self.assertNotIn(str(copy), git(self.repo, "worktree", "list"))
        self.assertNotIn(str(copy), leftovers.kept(self.engine.store))

    def test_the_command_makes_it_at_the_callers_commit_and_names_its_agent(self):
        head = self.commit("a")
        copy = self.copy("HEAD", self.work)
        self.assertEqual((copy.parent, git(copy, "rev-parse", "HEAD"), git(copy, "branch", "--show-current")), (self.root / ".herdr/worktrees/test-copies", head, ""))
        self.assertEqual(json.loads(leftovers.note_of(copy).read_text()), {"agent": "merge checker", "session": "s1", "repo": "r", "ticket": "7"})
        with self.assertRaises(ToolError):
            self.copy("no-such-commit")
        self.assertEqual(len(list(copy.parent.iterdir())), 2)
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": ""}), self.assertRaisesRegex(ToolError, "Only a Claude session"):
            self.copy()

    def test_the_command_says_the_folder_on_both_streams(self):
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            leftovers.copy_command(self.engine, self.cfg, ["test-copy", "r/7", "main", "me"], None)
        self.assertTrue(Path(out.getvalue().strip()).is_dir())
        self.assertIn(out.getvalue().strip(), err.getvalue())

    def test_it_goes_with_a_merge_that_has_no_commit_once_agent_and_work_item_are_done(self):
        self.commit("a")
        copy = self.copy()
        git(copy, "merge", "-q", "--no-commit", "--no-ff", "workshop/7")
        (copy / "a").write_text("tried")
        (copy / "scratch.txt").write_text("left")
        self.session(copy, running=True)
        self.assert_stays(copy, "merge checker is still at work")
        self.session(copy)
        self.source.is_closed = False
        self.assert_stays(copy, "r/7 is still open")
        self.assertIn(f"kept     {copy} r/7 is still open", self.status())
        self.stopped(stands="finished", landed="merged", merged_by="ann", worktree="")
        mounts = self.root / "mountinfo"
        mounts.write_text(f"30 1 8:1 / / rw - ext4 /dev/a rw\n31 30 8:1 /x {copy}/my\\040data rw - ext4 /dev/a rw\n")
        with mock.patch.object(leftovers, "MOUNTS", mounts):
            self.assert_stays(copy, f"something is mounted in it, at {copy}/my data")
        self.assert_goes(copy)

    def test_an_edit_or_a_new_file_with_no_merge_keeps_it_and_an_ignored_one_doesnt(self):
        (self.repo / ".git" / "info" / "exclude").write_text("cache\n")
        copy = self.copy(self.commit("a"))
        self.session(copy)
        (copy / "cache").write_text("x")
        for name, staged in (("a", False), ("a", True), ("new.txt", False), ("new.txt", True)):
            (copy / name).write_text("mine")
            git(copy, "add", *([name] if staged else []))
            self.assert_stays(copy, f"it has work with no commit and no test merge: {name}")
            git(copy, "reset", "-q", "--hard")
        with mock.patch.object(self.tools, "processes_in", side_effect=lambda work: (copy / "new.txt").write_text("mine") and []):
            self.assert_stays(copy, "no test merge: new.txt")  # made during the checks
        (copy / "new.txt").unlink()
        self.assert_goes(copy)

    def marked_copy(self, mark):
        """A copy whose file `a` git status is told to skip."""
        copy = self.copy(self.commit("a"))
        self.session(copy)
        git(copy, "update-index", f"--{mark}", "a")
        return copy

    def test_an_edit_to_a_file_marked_assume_unchanged_keeps_it(self):
        copy = self.marked_copy("assume-unchanged")
        (copy / "a").write_text("mine")
        self.assert_stays(copy, "an edit to a, which is marked")
        self.assertIn("h a", git(copy, "ls-files", "-v"))  # the look clears no mark

    def test_an_edit_to_a_file_marked_skip_worktree_keeps_it_beside_a_test_merge_too(self):
        copy = self.marked_copy("skip-worktree")
        self.commit("b")
        git(copy, "merge", "-q", "--no-commit", "--no-ff", "workshop/7")
        with mock.patch.object(self.tools, "processes_in", side_effect=lambda work: (copy / "a").write_text("mine") and []):
            self.assert_stays(copy, "an edit to a, which is marked")  # made during the checks
        self.assertIn("S a", git(copy, "ls-files", "-v"))

    def test_a_marked_file_with_no_edit_or_not_on_disk_keeps_nothing(self):
        for mark in ("assume-unchanged", "skip-worktree"):
            for gone in (False, True):
                with self.subTest(mark=mark, gone=gone):
                    copy = self.copy()
                    git(copy, "reset", "-q", "--hard", self.commit(f"{mark}-{gone}"))
                    self.session(copy)
                    git(copy, "update-index", f"--{mark}", f"{mark}-{gone}")
                    if gone:
                        (copy / f"{mark}-{gone}").unlink()
                    else:
                        os.utime(copy / f"{mark}-{gone}", (1, 1))
                    self.stopped(stands="finished", landed="merged", merged_by="ann", worktree="")
                    self.assert_goes(copy)

    def test_edits_beside_a_merge_that_was_reset_keep_it(self):
        self.commit("a")
        copy = self.copy()
        self.session(copy)
        git(copy, "merge", "-q", "--no-commit", "--no-ff", "workshop/7")
        git(copy, "reset", "-q", "--", ".")
        (copy / "new.txt").write_text("mine")
        self.assert_stays(copy, "it has work with no commit and no test merge: a")
        self.assertTrue(Path(git(copy, "rev-parse", "--path-format=absolute", "--git-path", "MERGE_HEAD")).is_file())

    def with_submodule(self):
        """A copy of a commit with a submodule that was never checked out, so its folder is empty."""
        git(self.work, "update-index", "--add", "--cacheinfo", f"160000,{git(self.work, 'rev-parse', 'HEAD')},sub")
        git(self.work, "commit", "-q", "-m", "sub")
        copy = self.copy("workshop/7")
        self.session(copy)
        self.stopped(stands="finished", landed="merged", merged_by="ann", worktree="")
        return copy

    def test_a_file_in_a_submodule_folder_never_checked_out_keeps_it_beside_a_test_merge_too(self):
        copy = self.with_submodule()
        (copy / "sub" / "deep").mkdir(parents=True)
        (copy / "sub" / "deep" / "notes").write_text("mine")
        self.assert_stays(copy, f"it has {copy / 'sub' / 'deep' / 'notes'}, in a submodule folder git can't see into")
        git(copy, "merge", "-q", "--no-commit", "--no-ff", "-s", "ours", self.commit("b"))
        self.assert_stays(copy, "in a submodule folder")

    def test_an_empty_submodule_folder_keeps_nothing(self):
        copy = self.with_submodule()
        (copy / "sub" / "empty").mkdir(parents=True)
        self.assert_goes(copy)

    def test_a_submodule_repo_with_no_folder_left_keeps_it(self):
        copy = self.copy()
        self.session(copy)
        git(copy, "-c", "protocol.file.allow=always", "submodule", "--quiet", "add", str(self.root / "origin.git"), "sub")
        git(copy, "rm", "-q", "-f", "sub", ".gitmodules")
        self.assert_stays(copy, "it has a submodule repo of its own")

    def test_one_for_a_run_on_a_pr_goes_once_that_pr_is_closed(self):
        self.stopped(key="rev-9", stands="finished", worktree="", pr=PR, independent=True)
        copy = self.copy(key="rev-9")
        self.session(copy)
        self.engine.source_for = launch.source_for(self.cfg)
        for state in ("OPEN", "CLOSED"):
            with mock.patch("workshop.sources.run_json", return_value={"state": state}) as asked:
                (self.assert_goes(copy) if state == "CLOSED" else self.assert_stays(copy, "r/rev-9 is still open"))
            self.assertEqual(asked.call_args.args[:4], ("gh", "pr", "view", "9"))

    def test_a_helpers_goes_once_it_has_ended_while_its_session_runs(self):
        for inline in (False, True):
            copy = self.copy()
            for ends in ((), ("09:30:00",)):  # never, and before it was sent more work
                self.session(copy, running=True, helper="abc", ends=ends, inline=inline)
                self.assert_stays(copy, "merge checker is still at work")
            self.session(copy, running=True, helper="abc", ends=("09:30:00", "10:00:01"), inline=inline)
            self.source.is_closed = False
            self.assert_stays(copy, "r/7 is still open")
            self.source.is_closed = True
            self.assert_goes(copy)

    def test_it_stays_where_nobody_can_tell_whether_its_agent_has_ended(self):
        copy = self.copy()
        self.assert_stays(copy, "can't tell whether merge checker has ended")  # no folder of session records
        self.session(f"elsewhere, beside {copy}", running=True, helper="abc", ends=("10:00:01",))
        self.assert_stays(copy, "can't tell whether merge checker has ended")
        self.session(copy)
        shutil.rmtree(self.root / "claude" / "projects")
        self.assert_stays(copy, "can't tell whether merge checker has ended")  # ended, with no transcript left

    def test_the_head_of_a_squashed_pr_goes_though_no_branch_has_it(self):
        head = self.commit("a")
        git(self.work, "push", "-q", "origin", f"{head}:refs/pull/9/head")
        copy = self.copy(head)
        git(self.repo, "worktree", "remove", str(self.work))
        git(self.repo, "branch", "-D", "workshop/7")
        self.session(copy)
        self.assert_stays(copy, f"it has {head[:12]}, a commit found nowhere else")
        self.stopped(stands="finished", landed="merged", merged_by="ann", worktree="", pr=PR)
        self.tools.pr = {"state": "MERGED", "headRefOid": head}
        self.assert_goes(copy)

    def test_a_commit_found_nowhere_else_keeps_it_at_head_or_in_the_reflog_alone(self):
        for moved in (False, True):
            with self.subTest(moved=moved):
                copy = self.copy()
                self.session(copy)
                git(copy, "commit", "-q", "--allow-empty", "-m", copy.name)
                lone = git(copy, "rev-parse", "HEAD")
                if moved:
                    git(copy, "checkout", "-q", "main~0")
                why = f"it has {lone[:12]}, a commit found nowhere else"
                self.assert_stays(copy, why)
                self.assertIn(f"kept     {copy} {why}", self.status())
                self.assertEqual(json.loads(self.status(as_json=True))["copies"], {str(copy): why})
                git(self.repo, "branch", f"safe-{moved}", lone)
                self.assert_goes(copy)

    def test_a_folder_a_person_made_or_an_unread_file_stays(self):
        copy = self.copy()
        self.session(copy)
        note = leftovers.note_of(copy).read_text()
        for text, why in ((None, "a person made it"), ("{", "can't be read"), ("{}", "doesn't say which agent"), (json.dumps(json.loads(note) | {"repo": "other"}), "isn't a worktree of the repo")):
            with self.subTest(why):
                leftovers.note_of(copy).unlink(missing_ok=True) if text is None else leftovers.note_of(copy).write_text(text)
                self.assert_stays(copy, why)
        git(self.repo, "worktree", "remove", str(copy))
        self.assertEqual(leftovers.kept(self.engine.store), {})
        git(self.root, "clone", "-q", "origin.git", str(copy))
        leftovers.note_of(copy).write_text(note)
        self.assert_stays(copy, "isn't a worktree of the repo")
        shutil.rmtree(copy)
        copy.symlink_to(self.work)
        self.assert_stays(copy, "isn't a worktree of the repo")

    def test_a_process_below_it_or_a_repo_inside_it_keeps_it(self):
        copy = self.copy()
        self.session(copy)
        held = self.process_in(copy / "sub")
        self.assert_stays(copy, "a process still runs in it")
        held.kill()
        held.wait()
        git(copy, "init", "-q", "sub/inner")
        self.assert_stays(copy, f"it has another repo in it, at {copy / 'sub/inner'}")
        shutil.rmtree(copy / "sub")
        self.assert_goes(copy)

    def test_a_failed_check_keeps_it_and_the_others_are_still_looked_at(self):
        copies = sorted(self.copy() for _ in range(2))
        self.session(copies[0])
        with mock.patch.object(self.tools, "lone_commit", side_effect=[ToolError("no answer"), ""]):
            self.look()
        self.assertEqual((leftovers.kept(self.engine.store), copies[1].exists()), ({str(copies[0]): "no answer"}, False))
        self.assert_goes(copies[0])

    def test_a_work_item_is_read_once_a_look_and_one_that_fails_is_said(self):
        copies = [self.copy() for _ in range(2)]
        self.session(copies[0])
        with mock.patch.object(self.source, "closed", side_effect=ToolError("no answer")) as asked:
            self.look()
        self.assertEqual((asked.call_count, leftovers.kept(self.engine.store)), (1, dict.fromkeys(map(str, copies), "r/7 could not be read")))

    def test_the_file_of_a_copy_its_agent_removed_goes_and_a_persons_file_stays(self):
        copy = self.copy()
        mine = copy.with_name("mine.json")
        mine.write_text("{}")
        git(self.repo, "worktree", "remove", "--force", str(copy))
        for past, left in ((0, True), (leftovers.EVERY + 1, False)):
            self.now = mine.stat().st_mtime + past - leftovers.EVERY
            self.engine.store.write(leftovers.STATE, {})
            self.look()
            self.assertEqual((leftovers.note_of(copy).exists(), mine.exists()), (left, True))


if __name__ == "__main__":
    unittest.main()
