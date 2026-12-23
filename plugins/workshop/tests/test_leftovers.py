"""The hourly look at worktrees whose ticket is closed: features/leftovers.md. Real git, with stand-ins for herdr and tickets."""

import isolation  # noqa: F401
import contextlib
import os
import shutil
import subprocess
import sys
import tomllib
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_engine_dropping as dropping  # noqa: E402
from test_engine_dropping import PR, git  # noqa: E402
from workshop import system, tick  # noqa: E402
from workshop.engine_base import unbuilt  # noqa: E402
from workshop.features import leftovers  # noqa: E402
from workshop.pipeline import STEPS, load  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.store import Run  # noqa: E402
from workshop.tools import Tools  # noqa: E402

# As the real wt: it deletes a branch it counts as merged, unless told not to.
WT = """#!/bin/sh
for last; do :; done
branch=$(git -C "$last" branch --show-current)
git -C "$5" worktree remove "$last" || exit 1
case " $* " in *" --no-delete-branch "*) ;; *) git -C "$5" branch -q -d "$branch" ;; esac
"""


class RealGit(dropping.RealGit):
    snapshot, follow_pr = Tools.snapshot, Tools.follow_pr

    def processes_in(self, work, panes=()):
        return [one for one in system.working_in(work, set()) if "can't be read" not in one]  # those are the machine's, and have a test of their own

    def worktree(self, repo, branch, base, hooks=False):
        git(repo, "worktree", "add", "-q", str(self.work), branch)
        self.hooked.append(hooks)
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
                self.assertEqual((self.work.exists(), self.left().worktree, self.left().phase), (False, str(self.work) if self.left().status != "done" else "", ""))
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

    def cleared_at(self, step, pipeline=None, **fields):
        pipeline = pipeline or load("ticket")
        at = [s["id"] for s in pipeline["steps"]].index(step)
        self.engine.store.save(Run(repo="r", key="7", repo_path=str(self.repo), base="main", pipeline=pipeline, step=at, worktree=str(self.work), branch="workshop/7", pane="w5:1", reason="stopped", **{"status": "parked"} | fields))
        self.look()
        self.assertFalse(self.work.exists())
        return self.left()

    def test_an_answer_or_a_go_at_ci_leaves_the_checkout_you_are_in_alone(self):
        head = self.commit("a")
        git(self.work, "push", "-q", "origin", "workshop/7")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "unpushed, on main")
        mine = git(self.repo, "rev-parse", "main")
        self.tools.pr = {"state": "CLOSED", "headRefOid": head, "isDraft": True}
        self.tools.checks = lambda url: (head, [])
        for status, command in (("parked", lambda run: self.engine.answer(run, "watch again")), ("waiting", self.engine.approve)):
            with self.subTest(status), contextlib.chdir(self.repo):
                run = command(self.cleared_at("ci", status=status, phase="pushed", pr=PR))
                self.assertEqual((git(self.repo, "rev-parse", "main"), git(self.work, "rev-parse", "HEAD"), run.status), (mine, head, "running"))

    def test_a_pass_at_a_paired_review_reads_the_worktree_made_again(self):
        pipeline = load("ticket")
        at = [s["id"] for s in pipeline["steps"]].index("ai-review")
        security = tomllib.loads(STEPS.read_text(encoding="utf-8"))["step"]["security"] | {"id": "security", "kind": "agent", "then": pipeline["steps"][at]["then"]}
        pipeline["steps"].insert(at + 1, security)
        self.commit("a")
        run = self.cleared_at("ai-review", pipeline, together=True)
        self.source.is_closed = False
        with contextlib.chdir(self.root):
            run = self.engine.accept(run, "fine")
        self.assertEqual((run.status, run.current["id"], run.reads["ai-review"][0]), ("running", "security", git(self.work, "rev-parse", "HEAD^{tree}")))

    def test_a_command_refuses_with_nothing_changed_where_the_worktree_cant_be_made(self):
        run = self.cleared_at("ai-review")
        before = self.engine.store.path("r", "7").read_text()
        with mock.patch.object(self.tools, "worktree", side_effect=ToolError("no room")):
            for command in (self.engine.accept, self.engine.retry, self.engine.rethink):
                with self.subTest(command.__name__), self.assertRaisesRegex(ToolError, "no room"):
                    command(run, "go")
        self.assertEqual((run.worktree, self.engine.store.path("r", "7").read_text()), (str(self.work), before))

    def test_a_drop_removes_the_branch_only_where_it_holds_no_work(self):
        self.run_7()
        self.look()
        self.engine.drop(self.left())
        self.assertEqual((self.work.exists(), git(self.repo, "branch", "--list", "workshop/7")), (False, ""))
        git(self.repo, "worktree", "add", "-q", "-b", "workshop/7", str(self.work))
        self.commit("a")
        self.run_7()
        self.look()
        run = self.engine.drop(self.left())
        self.assertEqual((self.work.exists(), bool(git(self.repo, "branch", "--list", "workshop/7"))), (True, True))
        self.assertIn("1 commit that isn't on main", self.engine.kept_why(run))

    def hooks_on_the_branch(self):
        """A setup script and a git hook that only the branch has, each of which leaves a file where it ran."""
        ran = self.root / "ran"
        (self.work / ".githooks").mkdir()
        for name in ("setup.sh", ".githooks/post-checkout"):
            (self.work / name).write_text(f"#!/bin/sh\necho {name} >> {ran}\n")
            (self.work / name).chmod(0o755)
        git(self.work, "add", ".")
        git(self.work, "commit", "-q", "-m", "hooks")
        git(self.repo, "config", "core.hooksPath", ".githooks")
        return ran

    @unittest.skipUnless(shutil.which("wt"), "needs the real wt")
    def test_the_real_wt_runs_no_code_of_the_branch_for_a_drop(self):
        ran = self.hooks_on_the_branch()
        (self.root / "bin" / "wt").unlink()
        config = self.root / "wt.toml"
        config.write_text(f'worktree-path = "{self.work}"\npre-start.setup = "sh setup.sh"\n')
        with mock.patch.dict(os.environ, {"WORKTRUNK_CONFIG_PATH": str(config)}), mock.patch.object(self.tools, "worktree", Tools().worktree):
            for command in (self.engine.drop, lambda run: self.engine.answer(run, "go")):
                self.run_7()
                self.look()
                self.assertFalse(self.work.exists())
                self.assertEqual((command(self.left()).landed, self.work.is_dir(), ran.exists()), ("dropped", True, False))
            git(self.repo, "worktree", "remove", str(self.work))
            Tools().set_up(Tools().worktree(self.repo, "workshop/7", "main"))
            self.assertIn("setup.sh", ran.read_text())  # or the hook was never set up

    def with_wt(self, fails=""):
        """The real calls to `wt`, with a stand-in that logs each switch and hook, and fails the hook named here once."""
        asked, wt = self.root / "asked", self.root / "bin" / "wt"
        if fails:
            (self.root / "fail").write_text(fails)
        wt.write_text(f"""#!/bin/sh
case "$1" in
switch) echo "$*" >> {asked}; git -C {self.repo} worktree add -q {self.work} workshop/7 2>/dev/null && did=created || did=existing; echo '{{"action": "'$did'", "path": "{self.work}"}}' ;;
hook) echo "$2" >> {asked}; [ "$2" != "$(cat {self.root}/fail 2>/dev/null)" ] || {{ rm {self.root}/fail; exit 4; }} ;;
esac
""")
        self.addCleanup(mock.patch.stopall)
        for name in ("worktree", "pr_worktree", "lacks_setup", "set_up"):
            mock.patch.object(self.tools, name, getattr(Tools(), name)).start()
        self.source.is_closed = False
        return lambda: asked.read_text().splitlines()

    SWITCH = "switch workshop/7 --no-cd --yes --no-hooks --format=json"

    def test_a_review_runs_no_hook_and_a_later_retry_runs_them_once(self):
        run = self.cleared_at("implement")
        asked = self.with_wt()
        self.engine.review(run)
        self.assertEqual(asked(), [self.SWITCH])
        run = self.engine.retry(self.left())
        self.assertEqual((run.status, asked()), ("running", [self.SWITCH, "pre-start", "post-start"]))
        self.engine._park(run, "stopped again")
        self.engine.retry(run)
        self.assertEqual(asked(), [self.SWITCH, "pre-start", "post-start"])

    def test_a_hook_that_fails_stops_the_run_and_the_next_retry_runs_it_again(self):
        run = self.cleared_at("implement")
        asked = self.with_wt(fails="pre-start")
        run = self.engine.retry(run)
        self.assertEqual((run.status, "wt hook failed" in run.reason, run.phase), ("parked", True, ""))
        self.assertEqual((self.engine.retry(run).status, asked()), ("running", [self.SWITCH, "pre-start", "pre-start", "post-start"]))

    def test_a_ticket_that_cant_be_asked_about_runs_no_hook(self):
        run = self.cleared_at("implement")
        asked = self.with_wt()
        with mock.patch.object(self.source, "closed", side_effect=ToolError("no answer")):
            run = self.engine.retry(run)
        self.assertEqual((run.status, asked()), ("parked", [self.SWITCH]))
        self.assertIn("no answer", run.reason)

    def test_the_checkout_of_a_pr_runs_no_hook_either_until_work_goes_on_and_it_is_open(self):
        self.tools.pr = {"state": "CLOSED", "headRefOid": git(self.work, "rev-parse", "HEAD")}
        run = self.cleared_at("implement", pr=PR, reviewing=True)
        asked = self.with_wt()
        self.engine.review(run)
        self.source.is_closed = True
        run = self.engine.retry(self.left())
        switch = "switch pr:9 --no-cd --yes --no-hooks --format=json"
        self.assertEqual((asked(), run.status, run.worktree), ([switch], "running", str(self.work)))
        self.source.is_closed = False
        self.engine._park(run, "stopped again")
        self.engine.retry(run)
        self.assertEqual(asked(), [switch, "pre-start", "post-start"])

    def test_a_first_worktree_still_runs_its_hooks_as_it_is_made(self):
        git(self.repo, "worktree", "remove", str(self.work))
        asked = self.with_wt()
        self.engine.start("r", "7", self.repo, "main", load("ticket"), self.source)
        self.assertEqual(asked(), [self.SWITCH.replace(" --no-hooks", "")])

    def test_the_path_stays_where_the_worktree_cant_be_made_again(self):
        gate = {"id": "sign", "stage": "review", "kind": "gate", "report": "implement", "ask": "Fine?"}
        for name, step, status, command in (
            ("answer", "implement", "parked", lambda run: self.engine.answer(run, "go")),
            ("resume", "implement", "parked", lambda run: self.engine.resume(run)),
            ("reject", "sign", "waiting", lambda run: self.engine.reject(run, "no", to="implement")),
            ("start", "implement", "parked", lambda run: self.engine.start("r", "7", self.repo, "main", load("ticket"), self.source, restart=True)),
        ):
            with self.subTest(name):
                self.doCleanups()
                self.setUp()
                pipeline = load("ticket")
                pipeline["steps"].append(gate)
                run = self.cleared_at(step, pipeline, status=status)
                self.source.is_closed = False
                with mock.patch.object(self.tools, "worktree", side_effect=ToolError("no room")), contextlib.chdir(self.repo):
                    run = command(run)
                    self.assertEqual((run.status, self.left().worktree), ("parked", str(self.work)))
                    for reads in (self.engine.review, self.engine.accept):
                        with self.assertRaisesRegex(ToolError, "no room"):
                            reads(self.left())
                self.assertEqual((self.engine.retry(self.left()).status, self.work.is_dir()), ("running", True))

    def test_a_plan_at_a_gate_with_a_commit_still_counts_as_built(self):
        self.tools.unread = set()
        for built in (False, True):
            with self.subTest(built):
                if built:
                    git(self.repo, "worktree", "add", "-q", str(self.work), "workshop/7")
                    self.commit("a")
                self.assertEqual(unbuilt(self.tools, self.cleared_at("ai-review")), not built)

    def test_a_drop_ends_the_run_and_lists_the_branch_where_it_cant_be_checked(self):
        for why, answer in (("no room", {"side_effect": ToolError("no room")}), (f"it's checked out in {self.repo}", {"return_value": self.repo})):
            with self.subTest(why):
                if not self.work.exists():
                    git(self.repo, "worktree", "add", "-q", str(self.work), "workshop/7")
                self.run_7()
                self.look()
                with mock.patch.object(self.tools, "worktree", **answer):
                    run = self.engine.drop(self.left())
                self.assertEqual((run.landed, run.worktree, self.repo.is_dir()), ("dropped", "", True))
                self.assertIn(f"r/7 workshop/7: workshop couldn't check it for work: {why}", self.status())

    def test_a_restart_makes_a_new_worktree_and_a_tick_leaves_a_stacked_one_alone(self):
        self.run_7(below="6")
        self.stopped(key="6", repo_path=str(self.repo), worktree="", status="done", branch="workshop/6")
        self.look()
        self.engine.restack(self.left())
        self.assertEqual([e for e in self.engine.store.history() if e["type"] == "check_failed"], [])
        self.source.is_closed = False
        run = self.engine.start("r", "7", self.repo, "main", load("ticket"), self.source, restart=True)
        self.assertEqual((run.status, run.worktree, self.work.exists()), ("running", str(self.work), True))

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

    def test_a_removal_that_wt_refuses_is_said_once(self):
        self.run_7(phase="prompted")
        with mock.patch.object(self.tools, "remove_worktree", side_effect=ToolError("wt says no")):
            for _ in range(3):
                self.look()
        self.assertEqual([e["reason"] for e in self.engine.store.history() if e["type"] == "kept_worktree"], ["wt says no"])
        self.assertEqual(self.left().phase, "prompted")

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
        self.tools.pr = {"state": "MERGED", "headRefOid": head}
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
        shell, agent, started = (self.process_in(self.work).pid for _ in range(3))
        front = [{"pid": agent, "name": "claude"}, {"pid": started, "name": "claude"}]
        said = {"result": {"process_info": {"shell_pid": shell, "foreground_process_group_id": agent, "foreground_processes": front}}}
        with mock.patch("workshop.tools.run_json", return_value=said), mock.patch.object(Tools, "pane_exists", return_value=True):
            self.assertEqual([line.split()[0] for line in Tools().processes_in(self.work, ["w5:1"])], [str(started)])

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
