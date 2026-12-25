import isolation  # noqa: F401
import unittest
from unittest import mock

import test_engine_dropping as dropping
from fakes import FakeTools
from workshop.engine_base import APPROVALS
from workshop.pipeline import load
from workshop.store import Run
from workshop.tools import Tools

git = dropping.git


class PushTools(dropping.RealGit):
    unpushed, push, remote_tip, contains, fork_point = Tools.unpushed, Tools.push, Tools.remote_tip, Tools.contains, Tools.fork_point
    commit_all, made_here, merging, stage, force_push = Tools.commit_all, Tools.made_here, Tools.merging, Tools.stage, Tools.force_push


class ReplyCase(dropping.Case):
    replies = '[{"comment": 12, "reply": "Fixed", "fixed": true}]'

    def fix(self):
        """What the agent does between its start and its report."""

    def finish(self, repo_path, **pr):
        self.tools.pr = {"isDraft": True} | pr
        run = self.engine.start("r", "reply-9", repo_path, "main", load("reply"), self.source, pr=dropping.PR, replying=True)
        self.fix()
        return self.answer(run)

    def answer(self, run):
        files = self.engine.store.files(run)
        (files / "reply.md").write_text("## Decision\nAsk: post them?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n\n## Handover\n- Read it\n\nVERDICT: REPLIED\n")
        (files / "replies.json").write_text(self.replies)
        self.tools.statuses[run.agent] = "idle"
        return self.engine.advance(run)


class OnRealGit(ReplyCase):
    TOOLS = PushTools

    def setUp(self):
        super().setUp()
        self.repo, self.work = self.root / "repo", self.tools.work
        self.origin = self.root / "origin.git"
        git(self.root, "init", "-q", "--bare", "-b", "main", "origin.git")
        git(self.root, "clone", "-q", "origin.git", "repo")
        for name, value in (("user.name", "t"), ("user.email", "t@example.test")):
            git(self.repo, "config", name, value)
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "start")
        git(self.repo, "push", "-q", "origin", "main", "main:workshop/7")
        git(self.repo, "fetch", "-q")
        git(self.repo, "worktree", "add", "-q", "-B", "workshop/7", str(self.work), "origin/workshop/7")
        self.tools.pr_worktree = lambda *args: (self.work, "workshop/7")
        self.was = self.on_origin()

    def fix(self):
        git(self.work, "commit", "-q", "--allow-empty", "-m", "the fix")

    def head(self):
        return git(self.work, "rev-parse", "HEAD")

    def theirs(self):
        git(self.root, "clone", "-q", "-b", "workshop/7", "origin.git", "theirs")
        git(self.root / "theirs", "-c", "user.name=s", "-c", "user.email=s@example.test", "commit", "-q", "--allow-empty", "-m", "theirs")
        git(self.root / "theirs", "push", "-q", "origin", "workshop/7")

    def on_origin(self):
        return git(self.origin, "rev-parse", "workshop/7")

    def test_a_draft_has_the_fix_before_the_run_is_done_and_the_replies_wait(self):
        run = self.finish(self.repo)
        self.assertEqual((run.stands, run.label, run.replied), ("finished", "drafted", False), run.reason)
        self.assertEqual((self.on_origin(), run.left_unpushed), (self.head(), 0))

    def test_a_push_that_fails_stops_the_run_and_a_retry_sends_it(self):
        hook = self.origin / "hooks" / "pre-receive"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\necho 'branch rule says no' >&2\nexit 1\n")
        hook.chmod(0o755)
        run = self.finish(self.repo)
        self.assertEqual(run.stands, "stop")
        for said in ("branch rule says no", str(self.work), "workshop retry r/reply-9"):
            self.assertIn(said, run.reason)
        hook.unlink()
        run = self.engine.retry(run)
        self.assertEqual((run.stands, self.on_origin()), ("finished", self.head()), run.reason)

    def test_work_in_the_worktree_before_the_run_is_never_pushed_early(self):
        for before in ("a commit", "a new file"):
            with self.subTest(before):
                self.setUp()
                if before == "a commit":
                    git(self.work, "commit", "-q", "--allow-empty", "-m", "yours")
                else:
                    (self.work / "yours.txt").write_text("mine")
                run = self.finish(self.repo)
                self.assertEqual((run.stands, self.on_origin()), ("finished", self.was), run.reason)
                self.assertIn("aren't pushed" if before == "a commit" else "isn't pushed", self.engine.handover(run))
                self.assertIn("when the run began", self.engine.handover(run))

    def test_a_teammates_commit_the_agent_dropped_stays_on_github(self):
        def fix():
            self.theirs()
            git(self.work, "fetch", "-q")
            git(self.work, "checkout", "-q", "--detach", "origin/workshop/7")
            git(self.work, "checkout", "-q", "workshop/7")
            git(self.work, "commit", "-q", "--allow-empty", "-m", "the fix")

        self.fix = fix
        run = self.finish(self.repo)
        self.assertEqual((run.stands, git(self.origin, "log", "-1", "--format=%s", "workshop/7")), ("stop", "theirs"))
        self.assertIn("git push failed", run.reason)

    def test_a_pr_marked_ready_since_the_tick_began_gets_no_push(self):
        asked = mock.Mock(return_value={"state": "OPEN", "isDraft": False, "reviewDecision": "APPROVED"})
        self.tools.pr_state = lambda url, fresh=False: Tools.pr_state(self.tools, url, fresh)
        self.tools._warmed = lambda read, *args: {"state": "OPEN", "isDraft": True}
        with mock.patch("workshop.tools.run_json", asked):
            run = self.finish(self.repo)
        self.assertEqual((run.stands, self.on_origin()), ("finished", self.was), run.reason)
        self.assertIn("isn't a draft", self.engine.handover(run))


class WhatWaits(ReplyCase):
    TOOLS = FakeTools

    def setUp(self):
        super().setUp()
        self.tools.behind, self.tools.tips = 2, {"their-branch": "one"}

    def test_these_wait_for_your_go_and_say_so(self):
        for why, pr, tools in (("open to the team", {"isDraft": False}, {}), ("check config", {}, {"edited_checks": {"origin/their-branch": ["ci.yml"]}}), ("a secret", {}, {"in_branch": ["key.pem"]})):
            with self.subTest(why):
                self.setUp()
                vars(self.tools).update(tools)
                run = self.finish(self.root, **pr)
                self.assertEqual((run.stands, self.tools.pushes, run.left_unpushed), ("finished", 0, 2), run.reason)
                for said in (self.engine.handover(run), self.engine.next_action(run), self.tools.bodies[-1]):
                    self.assertIn("2 commits on their-branch aren't pushed.", said)

    def test_a_run_with_no_reply_is_finished_unless_a_fix_is_kept_back(self):
        for kept, shown in (([], (False, "done")), ([" M a.py"], (True, "drafted"))):
            with self.subTest(kept=kept):
                self.setUp()
                self.replies, self.tools.behind = "[]", 0
                self.fix = lambda kept=kept: setattr(self.tools, "changed", kept)
                run = self.finish(self.root, isDraft=False)
                self.assertEqual((run.stands, (run.with_you, run.label), run.replied), ("finished", shown, False), run.reason)
                self.assertNotIn("replied", [e["type"] for e in self.engine.store.events(run)])

    def test_emptying_the_files_of_a_finished_run_leaves_it_waiting_on_your_go(self):
        for why, replies, body in (("a draft", self.replies, False), ("a PR description", "[]", True), ("nothing", "[]", False)):
            with self.subTest(why):
                self.setUp()
                self.replies, self.tools.behind = replies, 0
                self.fix = lambda body=body: body and (self.engine.store.files(self.engine.store.load("r", "reply-9")) / "pr-body.md").write_text("New words")
                run = self.finish(self.root)
                files = self.engine.store.files(run)
                (files / "replies.json").write_text("[]")
                (files / "pr-body.md").unlink(missing_ok=True)
                self.assertEqual((run.stands, self.engine.store.load("r", "reply-9").with_you), ("finished", why != "nothing"), run.reason)

    def test_github_at_another_head_after_the_push_stops_the_run(self):
        self.tools.push = lambda work, branch: setattr(self.tools, "tips", {branch: "other"})
        run = self.finish(self.root)
        self.assertEqual(run.stands, "stop")
        self.assertIn("workshop retry r/reply-9", run.reason)

    def test_either_push_records_who_approved_first(self):
        for draft in (True, False):
            with self.subTest(draft=draft):
                self.setUp()
                self.engine.store.save(Run(repo="r", key="7", repo_path=str(self.root), base="main", pipeline=load("reply"), pr=dropping.PR, stands="finished"))
                self.tools.standing = {dropping.PR: ["sam"]}
                run = self.finish(self.root, isDraft=draft)
                if not draft:
                    self.assertEqual(self.engine.store.read(APPROVALS), {})
                    with mock.patch.object(self.engine, "source_for", return_value=mock.Mock()):
                        self.engine.send_replies(run)
                entry = self.engine.store.read(APPROVALS)[dropping.PR]
                self.assertEqual((entry["key"], entry["had"]), ("7", ["sam"]))


if __name__ == "__main__":
    unittest.main()
