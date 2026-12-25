import isolation  # noqa: F401
import contextlib
import io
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
from workshop.engine import Engine  # noqa: E402
from workshop.features.status import show_status  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.store import Run, Store  # noqa: E402
from workshop.tools import Tools  # noqa: E402
from cli_patch import cli_patch  # noqa: E402
from fakes import FakeSource, FakeThrottle, FakeTools, OnAPr, to_draft  # noqa: E402

PR = "https://example.test/o/r/pull/9"


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class RealGit(FakeTools):
    """Real git for what a drop checks and removes, so a branch can be seen to go."""

    changes, current_branch, tip, ahead, on_pr, head = Tools.changes, Tools.current_branch, Tools.tip, Tools.ahead, Tools.on_pr, Tools.head
    own_commits, has_branch, delete_branch, remove_worktree = Tools.own_commits, Tools.has_branch, Tools.delete_branch, Tools.remove_worktree
    unseen_work, submodule_repo, lone_commit, _been_on = Tools.unseen_work, Tools.submodule_repo, Tools.lone_commit, Tools._been_on
    made_elsewhere, lost_work = Tools.made_elsewhere, Tools.lost_work  # here, so no real force push in a test skips the check


class Case(unittest.TestCase):
    TOOLS = FakeTools

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.tools, self.source = self.TOOLS(self.root), FakeSource()
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: self.source, FakeThrottle(), clock=lambda: 1000.0)

    def stopped(self, key="7", **fields):
        fields = {"repo": "r", "repo_path": str(self.root), "base": "main", "worktree": str(self.tools.work), "branch": "workshop/7", "pane": "w5:1", "state": "held", "held_as": "stop"} | fields
        run = Run(key=key, pipeline=to_draft(), **fields)
        self.engine.store.save(run)
        return run


class OnRealGit(Case):
    TOOLS = RealGit

    def setUp(self):
        super().setUp()
        self.repo, self.work = self.root / "repo", self.tools.work
        git(self.root, "init", "-q", "--bare", "-b", "main", "origin.git")
        git(self.root, "clone", "-q", "origin.git", "repo")
        for name, value in (("user.name", "t"), ("user.email", "t@example.test")):
            git(self.repo, "config", name, value)
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "start")
        git(self.repo, "push", "-q", "origin", "main")
        git(self.repo, "worktree", "add", "-q", "-b", "workshop/7", str(self.work))
        # As wt does: it takes a clean worktree, and keeps a branch it can't see is merged.
        stub = self.root / "bin" / "wt"
        stub.parent.mkdir()
        stub.write_text('#!/bin/sh\nfor last; do :; done\nexec git -C "$5" worktree remove "$last"\n')
        stub.chmod(0o755)
        patched = mock.patch.dict(os.environ, {"PATH": f"{stub.parent}{os.pathsep}{os.environ['PATH']}"})
        patched.start()
        self.addCleanup(patched.stop)

    def commit(self, name):
        (self.work / name).write_text(name)
        git(self.work, "add", name)
        git(self.work, "commit", "-q", "-m", name)
        return git(self.work, "rev-parse", "HEAD")

    def drop(self, **fields):
        run = self.engine.drop(self.stopped(repo_path=str(self.repo), **fields))
        self.assertEqual((run.stands, run.landed), ("finished", "dropped"))
        return run

    def assert_gone(self, run):
        self.assertEqual((self.work.exists(), git(self.repo, "branch", "--list", "workshop/7"), self.tools.closed_workspaces), (False, "", ["w5:1"]))
        self.assertEqual((run.worktree, run.pane), ("", ""))

    def assert_kept(self, run, why):
        self.assertEqual((self.work.exists(), bool(git(self.repo, "branch", "--list", "workshop/7")), self.tools.closed_workspaces), (True, True, []))
        self.assertIn(why, self.engine.kept_why(run))

    def test_a_clean_run_leaves_nothing(self):
        self.assert_gone(self.drop())

    def test_a_run_squashed_into_the_base_by_its_pr_leaves_nothing(self):
        head = self.commit("a")
        git(self.repo, "merge", "-q", "--squash", "workshop/7")
        git(self.repo, "commit", "-q", "-m", "squashed")
        git(self.repo, "push", "-q", "origin", "main")
        self.tools.pr = {"state": "MERGED", "headRefOid": head}
        self.assert_gone(self.drop(pr=PR))

    def test_commits_that_arent_merged_keep_it_all(self):
        head = self.commit("a")
        for state in ("OPEN", "CLOSED"):
            with self.subTest(state):
                self.tools.pr = {"state": state, "headRefOid": head}
                self.assert_kept(self.drop(pr=PR), "workshop/7 has 1 commit that isn't on main or in a merged PR")

    def test_an_untracked_file_or_an_uncommitted_change_keeps_it_all(self):
        for name in ("note.txt", "a"):
            with self.subTest(name):
                (self.work / name).write_text("mine")
                self.assert_kept(self.drop(), "uncommitted or untracked files")
                self.commit(name)
                git(self.work, "push", "-q", "origin", "HEAD:main")

    def test_a_review_of_an_open_pr_leaves_nothing_as_github_has_it_all(self):
        head = self.commit("a")
        self.tools.pr = {"state": "OPEN", "headRefOid": head}
        self.assert_gone(self.drop(pr=PR, reviewing=True))

    def test_a_run_on_an_open_pr_keeps_what_it_committed(self):
        start = git(self.work, "rev-parse", "HEAD")
        head = self.commit("a")
        self.tools.pr = {"state": "OPEN", "headRefOid": head}
        self.assert_kept(self.drop(pr=PR, fixing=True, start=start), "1 commit of this run's")

    def test_a_checkout_kept_after_a_merge_outlasts_the_next_look_at_the_pr(self):
        git(self.work, "switch", "-q", "-c", "workshop/7-after")
        start = git(self.work, "rev-parse", "HEAD")
        self.commit("a")
        run = self.engine.drop(self.stopped(repo_path=str(self.repo), branch="workshop/7-after", pr=PR, merged_by="ann"))
        self.tools.pr = {"state": "MERGED", "isDraft": False, "headRefOid": start, "baseRefName": "main", "mergeCommit": {"oid": "x"}, "body": ""}
        run = self.engine.land(run)
        self.assertEqual((self.work.exists(), run.worktree, self.tools.closed_workspaces), (True, str(self.work), []))
        with self.assertRaisesRegex(ToolError, "1 commit that isn't on main"):
            self.engine.tidy(replace(run, landed="merged"))

    def while_removing(self, happens):
        """Runs `happens` between the check and the removal."""
        def remove(repo, work):
            happens()
            Tools.remove_worktree(self.tools, repo, work)
        return mock.patch.object(self.tools, "remove_worktree", side_effect=remove)

    def test_a_commit_made_after_the_check_keeps_the_branch_and_tells_you(self):
        made = []
        with self.while_removing(lambda: made.append(self.commit("late"))):
            self.drop()
        self.assertEqual(git(self.repo, "rev-parse", "workshop/7"), made[0])
        self.assertEqual(self.tools.notes, ["Workshop: 7 kept its branch"])
        self.assertIn("it moved after the check", self.tools.bodies[-1])
        for listed in (True, False):
            if not listed:
                git(self.repo, "branch", "-D", "workshop/7")
            with self.subTest(listed=listed):
                text, data = self.status(), json.loads(self.status(as_json=True))["kept"]
                self.assertEqual(("kept     r/7 workshop/7: it moved after the check" in text, "r/7" in data), (listed, listed))

    def status(self, as_json=False):
        with mock.patch.object(self.engine.throttle, "hold_new", lambda active: "", create=True), cli_patch("your_pile", return_value=""), mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(self.root)}), contextlib.redirect_stdout(io.StringIO()) as out:
            show_status(self.engine, {}, as_json)
        return out.getvalue()

    def test_a_branch_checked_out_elsewhere_after_the_check_stays(self):
        with self.while_removing(lambda: git(self.repo, "checkout", "-q", "--ignore-other-worktrees", "workshop/7")):
            self.drop()
        self.assertTrue(git(self.repo, "branch", "--list", "workshop/7"))
        self.assertIn("checked out in", self.tools.bodies[-1])

    def test_another_branch_checked_out_keeps_it_all(self):
        git(self.work, "switch", "-q", "-c", "other")
        self.assert_kept(self.drop(), "it's on other, not workshop/7")

    def both_ends(self, arrange, why, branch="workshop/7"):
        """Runs `arrange` in a fresh repo, then ends the run by a drop and again by a merge. An empty `why` means the worktree goes."""
        for merged in (False, True):
            with self.subTest(merged=merged, why=why):
                self.setUp()
                arrange()
                self.tools.pr = {"state": "MERGED" if merged else "OPEN", "headRefOid": git(self.work, "rev-parse", "HEAD")}
                fields = {"branch": branch} | ({} if branch == "workshop/7" else {"pr": PR, "fixing": True, "start": self.tools.pr["headRefOid"]})
                if merged:
                    run = self.stopped(repo_path=str(self.repo), stands="finished", landed="merged", merged_by="ann", **{"pr": PR} | fields)
                    if why:
                        with self.assertRaisesRegex(ToolError, why):
                            self.engine.tidy(run)
                    else:
                        self.engine.tidy(run)
                else:
                    run = self.drop(**fields)
                self.assertEqual(self.work.exists(), bool(why))
                self.assertEqual(self.tools.notes, ["Workshop: 7 kept its worktree"] if why else [])
                if why:
                    self.assertRegex(self.engine.kept_why(run), why)
                    self.assertRegex(self.tools.bodies[-1], why)

    def ignore(self, path, here, there):
        (self.repo / ".git" / "info" / "exclude").write_text(".env*\n*.db\n*.sqlite*\nnode_modules/\n")
        for root, text in ((self.work, here), (self.repo, there)):
            if text is not None:
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                (root / path).write_text(text)

    def test_an_ignored_file_that_is_only_here_keeps_the_worktree(self):
        for path, there, why in ((".env", None, r"git ignores \.env"), ("app/.env.local", "b", r"git ignores app/\.env\.local"), (".env", "a", ""), ("data/x.db", None, r"git ignores data/x\.db"), ("x.sqlite3", "b", r"git ignores x\.sqlite3"), ("node_modules/x/.env", None, "")):
            self.both_ends(lambda: self.ignore(path, "a", there), why)

    def tracked(self):
        self.commit("a")
        git(self.work, "push", "-q", "origin", "HEAD:main")

    def test_a_file_hidden_from_git_status_keeps_the_worktree(self):
        for flag in ("--assume-unchanged", "--skip-worktree"):
            def hide():
                self.tracked()
                git(self.work, "update-index", flag, "a")
                (self.work / "a").write_text("mine")
            self.both_ends(hide, "git status skips edits to a,")

    def submodule(self):
        """A pushed submodule at `lib`, in a worktree that is otherwise on the base."""
        config = {"protocol.file.allow": "always", "user.name": "t", "user.email": "t@example.test"}
        env = {"GIT_CONFIG_COUNT": str(len(config))}
        for n, (name, value) in enumerate(config.items()):
            env |= {f"GIT_CONFIG_KEY_{n}": name, f"GIT_CONFIG_VALUE_{n}": value}
        patched = mock.patch.dict(os.environ, env)
        patched.start()
        self.addCleanup(patched.stop)
        git(self.root, "init", "-q", "-b", "main", "lib")
        (self.root / "lib" / "f").write_text("one")
        git(self.root / "lib", "add", "f")
        git(self.root / "lib", "commit", "-q", "-m", "f")
        git(self.work, "submodule", "add", "-q", str(self.root / "lib"), "lib")
        git(self.work, "commit", "-q", "-m", "lib")
        git(self.work, "push", "-q", "origin", "HEAD:main")

    def test_a_submodule_repo_of_its_own_keeps_the_worktree(self):
        def deinit():
            self.submodule()
            git(self.work, "submodule", "--quiet", "deinit", "--force", "lib")

        for arrange in (self.submodule, deinit):
            self.both_ends(arrange, "it has a submodule repo of its own")

    def test_a_submodule_never_checked_out_there_keeps_nothing(self):
        self.submodule()
        other = self.root / "other"
        git(self.repo, "worktree", "add", "-q", "--detach", str(other), "origin/main")
        self.assertEqual(self.tools.unseen_work(other, self.repo), "")

    def test_a_detached_commit_that_no_branch_holds_keeps_a_merged_runs_worktree(self):
        def on_a_remote():
            git(self.work, "push", "-q", "origin", "HEAD:refs/heads/kept")

        for held, why in ((lambda: None, "detached at [0-9a-f]+, a commit no branch holds"), (on_a_remote, ""), (lambda: git(self.work, "branch", "kept"), "")):
            with self.subTest(why=why):
                self.setUp()
                git(self.work, "switch", "-q", "--detach")
                self.commit("a")
                held()
                run = self.stopped(repo_path=str(self.repo), branch="workshop/7-after-merge", pr=PR, stands="finished", landed="merged", merged_by="ann")
                with self.assertRaisesRegex(ToolError, why) if why else contextlib.nullcontext():
                    self.engine.tidy(run)
                self.assertEqual((self.work.exists(), self.tools.notes), (bool(why), ["Workshop: 7 kept its worktree"] if why else []))

    def test_a_pr_closed_without_a_merge_checks_for_unseen_work_too(self):
        for there, why in ((None, r"git ignores \.env"), ("a", "")):
            with self.subTest(why=why):
                self.setUp()
                self.ignore(".env", "a", there)
                self.tools.pr = {"state": "CLOSED", "isDraft": False, "reviewDecision": "", "headRefOid": git(self.work, "rev-parse", "HEAD")}
                run = self.engine.land(self.stopped(repo_path=str(self.repo), pr=PR, stands="finished"))
                self.assertEqual((run.landed, self.work.exists()), ("closed", bool(why)))
                self.assertRegex(self.engine.kept_why(run), why or "^$")

    def test_a_worktree_workshop_has_no_record_of_making_stays(self):
        def theirs():
            git(self.work, "switch", "-q", "-c", "their-branch")

        self.both_ends(theirs, "no record that it made this worktree", "their-branch")


class Dropping(Case):
    def setUp(self):
        super().setUp()
        self.tools.work.mkdir()
        self.tools.on_branch, self.tools.ahead_count = "workshop/7", 0

    def test_a_check_that_fails_keeps_it_and_the_run_still_ends(self):
        with mock.patch.object(self.tools, "changes", side_effect=ToolError("git broke")):
            run = self.engine.drop(self.stopped())
        self.assertEqual((run.stands, run.landed, self.tools.removed, self.tools.closed_workspaces, self.engine.kept_why(run)), ("finished", "dropped", [], [], "git broke"))

    def test_a_check_for_unseen_work_that_cant_be_read_keeps_it(self):
        with mock.patch.object(self.tools, "unseen_work", side_effect=ToolError("git broke")):
            run = self.engine.drop(self.stopped())
        self.assertEqual((self.tools.removed, self.engine.kept_why(run)), ([], "workshop couldn't check for work git status can't see: git broke"))
        self.assertEqual(self.tools.notes, ["Workshop: 7 kept its worktree"])

    def test_a_merged_run_says_why_it_stays_once(self):
        run = self.stopped(stands="finished", landed="merged", merged_by="ann")
        with mock.patch.object(self.tools, "unseen_work", return_value="mine"):
            self.engine._tidy(run)
            self.engine._tidy(run)
        self.assertEqual(self.tools.notes, ["Workshop: 7 kept its worktree"])

    def test_a_notice_that_failed_to_send_goes_out_on_the_next_tidy(self):
        run = self.stopped(stands="finished", landed="merged", merged_by="ann")
        with mock.patch.object(self.tools, "unseen_work", return_value="mine"):
            with mock.patch.object(self.tools, "notify", side_effect=ToolError("no notifier")):
                self.engine._tidy(run)
            self.engine._tidy(run)
        self.assertEqual(self.tools.notes, ["Workshop: 7 kept its worktree"])

    def test_a_merged_run_that_waits_keeps_a_worktree_with_unseen_work(self):
        run = self.stopped(stands="working", merged_by="ann")
        with mock.patch.object(self.tools, "unseen_work", return_value="mine"):
            self.engine._follow(run, {"id": "x"}, {"wait": 60, "max": 3}, "LATER", "")
        self.assertEqual((self.tools.removed, run.worktree), ([], str(self.tools.work)))

    def test_a_notice_that_cant_be_sent_is_logged_and_the_worktree_stays(self):
        with mock.patch.object(self.tools, "unseen_work", return_value="mine"), mock.patch.object(self.tools, "notify", side_effect=ToolError("no notifier")):
            run = self.engine.drop(self.stopped())
        self.assertEqual((run.stands, self.tools.removed, self.engine.kept_why(run)), ("finished", [], "mine"))
        self.assertIn("notice: no notifier", [e.get("reason") for e in self.engine.store.events(run)])

    def test_a_kept_branch_is_still_listed_where_git_cant_say_it_exists(self):
        run = self.stopped(stands="finished", landed="dropped", worktree="", kept_branch="it moved")
        with mock.patch.object(self.tools, "has_branch", side_effect=FileNotFoundError("moved")):
            self.assertEqual(self.engine.kept_why(run), "it moved")

    def test_a_shared_checkout_stays_with_the_other_runs_pane(self):
        for fields, holds in (({"replying": True, "pr": PR}, ""), ({}, str(self.tools.work))):
            with self.subTest(**fields):
                self.stopped("other", pane="w5:1")
                run = self.engine.drop(self.stopped(**fields))
                self.assertEqual((run.stands, run.worktree, self.tools.removed, self.tools.closed, self.tools.closed_workspaces), ("finished", holds, [], [], []))
                self.assertEqual(self.engine.store.load("r", "other").worktree, str(self.tools.work))

    def test_a_clean_up_that_fails_never_stops_the_drop(self):
        self.stopped("other")
        with mock.patch.object(self.tools, "close_pane", side_effect=ToolError("herdr is gone")):
            run = self.engine.drop(self.stopped(replying=True, pr=PR, pane="w5:2"))
        self.assertEqual((run.stands, run.landed), ("finished", "dropped"))
        self.assertIn("clean-up after the drop: herdr is gone", [e.get("reason") for e in self.engine.store.history()])

    def test_a_run_on_an_unmerged_pr_with_no_start_recorded_is_kept(self):
        self.tools.pr = {"state": "OPEN", "headRefOid": "one"}
        run = self.engine.drop(self.stopped(fixing=True, pr=PR))
        self.assertIn("didn't record where this run began", self.engine.kept_why(run))

    def test_hidden_test_copies_come_out_before_the_check(self):
        with mock.patch.object(self.tools, "unlay", return_value=[], create=True) as unlay:
            run = self.engine.drop(self.stopped(hidden_laid=["tests/test_hidden.py"]))
        self.assertEqual((unlay.call_count, run.hidden_laid, run.worktree), (1, [], ""))

    def test_a_restart_makes_a_new_worktree(self):
        self.engine.drop(self.stopped("DE-1", repo="repo"))
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, restart=True)
        self.assertEqual((run.worktree, self.tools.worktrees, run.stands), (str(self.tools.work), 1, "working"))

    def test_status_lists_a_finished_run_that_kept_its_checkout(self):
        self.tools.ahead_count = 2
        self.engine.drop(self.stopped())
        self.stopped("old", stands="finished", landed="dropped")
        self.stopped("gone", stands="finished", landed="dropped", worktree=str(self.root / "gone"))
        self.stopped("clean", stands="finished", landed="dropped", worktree="")
        self.stopped("review", stands="finished", worktree=str(self.tools.work))
        why = f"{self.tools.work}: workshop/7 has 2 commits that aren't on main or in a merged PR"
        for as_json in (True, False):
            with self.subTest(as_json=as_json), mock.patch.object(self.engine.throttle, "hold_new", lambda active: "", create=True), cli_patch("your_pile", return_value=""), mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(self.root)}), contextlib.redirect_stdout(io.StringIO()) as out:
                show_status(self.engine, {}, as_json)
            if as_json:
                self.assertEqual(json.loads(out.getvalue())["kept"], {"r/7": why, "r/old": f"{self.tools.work}: dropped before workshop recorded why"})
            else:
                self.assertIn(f"kept     r/7 {why}", out.getvalue())

    def test_status_lists_a_landed_run_that_kept_its_checkout(self):
        run = self.stopped(stands="finished", landed="merged")
        self.tools.remove_fails = True
        self.engine._tidy(run)
        self.assertEqual(self.engine.kept_why(run), "wt: worktree has uncommitted changes")
        shutil.rmtree(self.tools.work)
        self.assertEqual(self.engine.kept_why(run), "")


class Unpushed(OnAPr):
    """A reply or conflict run that ends with commits only on this machine."""

    REPLY = {"name": "x", "steps": [{"id": "ai-review", "kind": "agent", "prompt": "ai-review.md", "verdict": ["PASS"]}]}

    def reply(self, count):
        self.tools.behind = count
        run = self.engine.start("r", "reply-7", self.root, "main", self.REPLY, self.source, pr=self.URL, replying=True)
        (self.engine.store.files(run) / "ai-review.md").write_text("VERDICT: PASS\n")
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        return self.engine.advance(run)

    def conflict(self, count):
        run = self.engine.start("r", "conflict-7", self.root, "main", load("fix-conflict"), self.source, pr=self.URL, fixing=True, resolving=True)
        (self.engine.store.files(run) / "fix-conflict.md").write_text("Merged.\n\nVERDICT: FIXED\n")
        self.tools.statuses[run.agent] = "idle"
        run = self.engine.advance(run)
        self.tools.behind, self.tools.ci = count, self.GREEN  # as where you pass a ci step that stopped before its push
        return self.later(run)

    def test_the_notice_and_status_say_how_many_and_where(self):
        for ends in (self.reply, self.conflict):
            for count, line in ((2, "2 commits on their-branch aren't pushed."), (0, "")):
                with self.subTest(ends=ends.__name__, count=count):
                    self.setUp()
                    run = ends(count)
                    self.assertEqual(run.stands, "finished", run.reason)
                    notice = self.tools.bodies[-1]
                    self.assertEqual(("pushed" in notice, line in notice), (bool(count), True))
                    self.assertEqual(self.engine.unpushed_left(run), line)

    def test_a_drop_and_a_pr_that_ends_mid_fix_both_count_them(self):
        for ends in ("drop", "merged"):
            with self.subTest(ends):
                self.setUp()
                run = self.engine.start("r", "conflict-7", self.root, "main", load("fix-conflict"), self.source, pr=self.URL, fixing=True, resolving=True)
                self.tools.behind = 2
                if ends == "drop":
                    run.stands = "stop"
                    self.engine.drop(run)
                else:
                    self.engine._end_fixes(self.URL, ends)
                self.assertIn("2 commits on their-branch", " ".join(self.tools.bodies))
                self.assertEqual(self.engine.store.load("r", "conflict-7").left_unpushed, 2)

    def test_the_send_clears_it_even_once_origin_loses_the_branch(self):
        run = self.reply(2)
        with mock.patch.object(self.engine, "source_for", return_value=mock.Mock()):
            run = self.engine.send_replies(run)
        with mock.patch.object(self.tools, "unpushed", side_effect=ToolError("unknown revision")):
            self.assertEqual(self.engine.unpushed_left(run), "")

    def test_a_count_git_cant_make_says_what_the_run_ended_with(self):
        run = self.reply(2)
        with mock.patch.object(self.tools, "unpushed", side_effect=ToolError("unknown revision")):
            self.assertIn("ended with 2 commits on their-branch", self.engine.unpushed_left(run))

    def test_status_prints_them_in_text_and_json(self):
        run = self.reply(2)
        ref, line = f"r/{run.key}", "2 commits on their-branch aren't pushed."
        for as_json in (True, False):
            with self.subTest(as_json=as_json), mock.patch.object(self.engine.throttle, "hold_new", lambda active: "", create=True), cli_patch("your_pile", return_value=""), mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(self.root)}), contextlib.redirect_stdout(io.StringIO()) as out:
                show_status(self.engine, {}, as_json)
            if as_json:
                self.assertEqual(json.loads(out.getvalue())["unpushed"], {ref: line})
            else:
                self.assertIn(f"unpushed {ref} {line}", out.getvalue())

    def test_a_count_that_fails_at_the_end_is_never_read_as_none(self):
        line = "Workshop can't count the unpushed commits on their-branch."
        with mock.patch.object(self.tools, "unpushed", side_effect=ToolError("unknown revision")):
            run = self.reply(2)
            self.assertIn(line, self.tools.bodies[-1])
            self.assertEqual(self.engine.unpushed_left(run), line)
        with mock.patch.object(self.tools, "has_branch", side_effect=FileNotFoundError("moved")):
            self.assertEqual(self.engine.unpushed_left(run), line)

    def test_a_checkout_that_has_gone_is_counted_from_the_branch(self):
        run = self.reply(2)
        shutil.rmtree(run.worktree)
        with mock.patch.object(self.tools, "unpushed", return_value=3) as unpushed:
            self.assertIn("3 commits on their-branch aren't pushed.", self.engine._count_unpushed(run))
        unpushed.assert_called_once_with(Path(run.repo_path), "their-branch", "their-branch")

    def test_a_drop_takes_a_reply_or_ci_fix_that_committed_nothing(self):
        for fields in ({"replying": True}, {"fixing": True}):
            with self.subTest(**fields):
                self.setUp()
                run = self.engine.start("r", "pr-7", self.root, "main", self.REPLY, self.source, pr=self.URL, **fields)
                run.branch = "workshop/pr-7"  # a drop keeps the worktree of any other branch on a PR
                self.tools.on_branch, run.stands = run.branch, "stop"
                self.tools.pr = {"headRefOid": self.tools.head(Path(run.worktree))}
                run = self.engine.drop(run)
                self.assertEqual((run.worktree, self.engine.kept_why(run)), ("", ""))

    def test_a_push_of_your_own_clears_it(self):
        run = self.reply(2)
        self.tools.behind = 0
        self.assertEqual(self.engine.unpushed_left(run), "")


if __name__ == "__main__":
    unittest.main()
