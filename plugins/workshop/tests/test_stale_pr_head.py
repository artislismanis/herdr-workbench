"""The `ci` step while GitHub still gives an older head of the PR than the one workshop pushed: docs/how-to/deploy.md, "A fix run on the PR"."""

import isolation  # noqa: F401
import json
import random
from unittest import mock

import test_engine_dropping as dropping
import test_reply_pushes as replies
from fakes import OnAPr
from workshop import lead, learn
from workshop.engine_base import CI_NONE, CI_SETTLE, MOVED
from workshop.pipeline import load
from workshop.shell import ToolError
from workshop.tools import Tools

git = dropping.git
BRANCH = "workshop/7"
OLD_WAY = "The PR's head is {}, not the fix workshop pushed, so someone else has pushed. Look before going on."


class GitHubTools(replies.PushTools):
    """Real git, and the real reads of a PR's health, with GitHub's answer set by the test."""

    health, warm, _seed, _warmed = Tools.health, Tools.warm, Tools._seed, Tools._warmed


class OnRealGit(replies.ReplyCase):
    TOOLS = GitHubTools

    def setUp(self):
        super().setUp()
        self.now, self.asked = 1000.0, 0
        self.engine.clock = lambda: self.now
        self.repo, self.work, self.origin = self.root / "repo", self.tools.work, self.root / "origin.git"
        git(self.root, "init", "-q", "--bare", "-b", "main", "origin.git")
        git(self.root, "clone", "-q", "origin.git", "repo")
        for name, value in (("user.name", "t"), ("user.email", "t@example.test")):
            git(self.repo, "config", name, value)
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "start")
        git(self.repo, "push", "-q", "origin", "main")
        git(self.repo, "worktree", "add", "-q", "-b", BRANCH, str(self.work))
        self.old = self.commit("before")
        git(self.work, "push", "-q", "-u", "origin", BRANCH)
        self.tools.pr, self.tools.pr_worktree = {"isDraft": True}, lambda *args: (self.work, BRANCH)
        self.github, self.checks = self.old, []
        patched = mock.patch("workshop.tools.run_json", self.answer_health)
        patched.start()
        self.addCleanup(patched.stop)

    def answer_health(self, *argv, **_):
        self.assertEqual(argv[:3], ("gh", "pr", "view"))
        self.asked += 1
        return {"state": "OPEN", "isDraft": True, "mergeable": "MERGEABLE", "headRefOid": self.github, "statusCheckRollup": self.checks}

    def ran(self, state):
        return [{"__typename": "CheckRun", "name": "test", "status": "COMPLETED", "conclusion": state}]

    def commit(self, name, *more):
        git(self.work, "commit", "-q", "--allow-empty", "-m", name, *more)
        return git(self.work, "rev-parse", "HEAD")

    def pushed(self, *amend):
        run = self.engine.start("r", "ci-7", self.repo, "main", load("fix-ci"), self.source, pr=dropping.PR, fixing=True, commands={"ci": "make ci"})
        self.new = self.commit("the fix", *amend)
        (self.engine.store.files(run) / "fix-ci.md").write_text("test failed: a typo\n\nVERDICT: FIXED\n")
        self.tools.statuses[run.agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual((run.current["id"], run.phase, git(self.origin, "rev-parse", BRANCH)), ("ci", "pushed", self.new), run.reason)
        return run

    def later(self, run, seconds=CI_SETTLE + 1):
        """The next look, by a new process, so the run comes from its file."""
        self.now += seconds
        self.engine.save(run)
        return self.engine.advance(self.engine.store.load("r", run.key))

    def waits(self, run):
        self.assertEqual((run.stands, run.current["id"], run.reason, self.tools.notes), ("working", "ci", "", []))

    def blames(self, run, head):
        self.assertEqual((run.stands, run.reason, run.reason_code), ("stop", OLD_WAY.format(head[:7]), "changed"))
        self.assertEqual([command for _, command, _ in self.engine.choices(run)[0]], ["retry", "override"])

    def theirs(self):
        git(self.root, "clone", "-q", "-b", BRANCH, "origin.git", "theirs")
        git(self.root / "theirs", "-c", "user.name=s", "-c", "user.email=s@example.test", "commit", "-q", "--allow-empty", "-m", "theirs")
        git(self.root / "theirs", "push", "-q", "origin", BRANCH)
        return git(self.root / "theirs", "rev-parse", "HEAD")

    def test_a_read_from_before_the_push_is_made_again(self):
        for amend in ((), ("--amend",)):
            with self.subTest(amend=amend):
                self.setUp()
                self.checks = self.ran("FAILURE")
                self.tools.warm("health", dropping.PR)
                run = self.pushed(*amend)
                self.github, self.checks = self.new, self.ran("SUCCESS")
                self.assertEqual(self.later(run).stands, "finished", run.reason)

    def test_an_old_head_is_waited_out_and_its_checks_count_for_nothing(self):
        for checks in ([], self.ran("SUCCESS"), self.ran("FAILURE")):
            with self.subTest(checks=checks):
                self.setUp()
                run, self.checks = self.pushed(), checks
                began, starts = run.started_at, len(self.tools.ci_started)
                for _ in range(2):
                    run = self.later(run, 700)
                    self.waits(run)
                    self.assertEqual((run.started_at, len(self.tools.ci_started), self.head(), git(self.origin, "rev-parse", BRANCH)), (began, starts, self.new, self.new))
                    self.assertNotIn("VERDICT", (self.engine.store.files(run) / "ci.md").read_text())

    def head(self):
        return git(self.work, "rev-parse", "HEAD")

    def test_the_wait_ends_at_the_deadline_and_a_plain_retry_waits_again(self):
        run = self.later(self.pushed(), 60 * 60)
        self.waits(run)
        run = self.later(run, 1)
        for _ in range(2):
            self.assertEqual((run.stands, run.reason_code), ("stop", "broken"))
            self.assertEqual(run.reason, f"GitHub still has the old head of the PR, {self.old[:7]}, 60 minutes after workshop pushed {self.new[:7]}. That push is on origin. Retry to wait again.")
            self.assertEqual((MOVED in run.reason, lead.stopped(run), learn._kind(run.reason, run.reason_code)), (False, run.reason, "CI"))
            run = self.engine.retry(run)
            self.assertEqual((run.stands, run.current["id"], self.head()), ("working", "ci", self.new), run.reason)
            run = self.later(run, 60 * 60)
            self.assertEqual(run.stands, "working", run.reason)
            run = self.later(run, 1)
        run = self.engine.retry(run)
        self.github, self.checks = self.new, self.ran("SUCCESS")
        run = self.later(self.later(run))
        self.assertEqual((run.stands, run.label), ("finished", "green"), run.reason)

    def test_a_rule_that_gave_ci_longer_moves_the_end_of_the_wait(self):
        run = self.pushed()
        run.watch_until = run.started_at + 90 * 60
        run = self.later(run, 90 * 60)
        self.waits(run)
        self.assertIn(" 90 minutes after workshop pushed ", self.later(run, 1).reason)

    def test_a_head_outside_the_history_of_the_push_stops_at_once(self):
        for case in ("rewritten", "never fetched"):
            with self.subTest(case):
                self.setUp()
                run = self.pushed(*(["--amend"] if case == "rewritten" else []))
                self.github = self.old if case == "rewritten" else "f" * 40
                self.blames(self.later(run), self.github)

    def test_a_branch_that_moved_or_went_stops_at_once(self):
        for case in ("moved", "gone"):
            with self.subTest(case):
                self.setUp()
                run = self.later(self.pushed())
                self.waits(run)
                if case == "moved":
                    self.theirs()
                else:
                    git(self.origin, "update-ref", "-d", f"refs/heads/{BRANCH}")
                self.blames(self.later(run), self.old)

    def test_a_failed_read_of_origin_blames_nobody_and_a_retry_clears_it(self):
        run = self.pushed()
        with mock.patch.object(self.tools, "remote_tip", side_effect=ToolError("git ls-remote failed: no route to host")):
            run = self.later(run)
        self.assertEqual((run.stands, run.reason), ("stop", "ci failed: git ls-remote failed: no route to host"))
        run = self.engine.retry(run)
        self.assertEqual(self.later(run).stands, "working", run.reason)

    def test_new_checks_get_their_usual_time_once_github_catches_up(self):
        run = self.pushed()
        run.resolving = True  # as a conflict fix passes where no checks run
        run = self.later(run, CI_NONE + 100)
        self.github = self.new
        for seconds in (1, CI_SETTLE - 1, CI_NONE - CI_SETTLE + 1):  # the catch-up, too soon to look, and the last look that waits
            run = self.later(run, seconds)
            self.waits(run)
        run = self.later(run, 1)
        self.assertEqual(run.stands, "finished", run.reason)
        self.assertIn("No checks ran on the push", (self.engine.store.files(run) / "ci.md").read_text())

    def test_heads_that_agree_cost_one_read(self):
        run = self.pushed()
        self.github, self.checks, self.asked = self.new, self.ran("IN_PROGRESS"), 0
        with mock.patch.object(self.tools, "remote_tip", side_effect=AssertionError("asked origin")):
            self.waits(self.later(run))
        self.assertEqual(self.asked, 1)

    def test_a_run_file_from_before_the_field_goes_on(self):
        run = self.pushed()
        self.engine.save(run)
        path = next(self.engine.store.root.glob("runs/*ci-7.json"))
        saved = json.loads(path.read_text())
        held = saved.get("run", saved)
        self.assertEqual(held.pop("stale_head"), "")
        path.write_text(json.dumps(saved))
        self.now += CI_SETTLE + 1
        self.waits(self.engine.advance(self.engine.store.load("r", "ci-7")))


class AnyOrder(OnAPr):
    """GitHub gives the old head, then the pushed one, with any checks on each and any time between looks."""

    def test_only_the_pushed_heads_checks_judge_and_only_once_they_had_their_time(self):
        pick, ended = random.Random(1293), set()
        for turn in range(150):
            self.setUp()
            run = self.engine.start("r", "ci-7", self.root, "main", load("fix-ci"), self.source, pr=self.URL, fixing=True, commands={"ci": "make ci"})
            (self.engine.store.files(run) / "fix-ci.md").write_text("test failed: a typo\n\nVERDICT: FIXED\n")
            self.tools.statuses[run.agent] = "idle"
            run = self.engine.advance(run)
            run.resolving = True
            since, old_looks, ours, step = self.now, pick.randint(0, 5), self.tools.head(self.tools.work), run.step
            pushes, starts, waiting = self.tools.pushes, len(self.tools.ci_started), False
            for look in range(old_looks + 8):
                stale = look < old_looks
                self.tools.ci_head = "old1" if stale else ours
                self.tools.ci = pick.choice([[], self.RED, self.GREEN])
                self.now += pick.randint(1, 600)
                waited = self.now - since
                caught_up = not stale and waiting
                waiting = stale and (waiting or waited >= CI_SETTLE)
                self.engine.save(run)
                run = self.engine.advance(self.engine.store.load("r", "ci-7"))
                with self.subTest(turn=turn, look=look, stale=stale, waited=waited, checks=self.tools.ci):
                    if caught_up:
                        since = self.now
                    if stale or caught_up or waited < CI_SETTLE or not self.tools.ci and waited <= CI_NONE:
                        self.assertEqual((run.stands, run.step, run.started_at), ("working", step, since), run.reason)
                        self.assertEqual((self.tools.pushes, len(self.tools.ci_started)), (pushes, starts))
                    else:
                        verdict = "FAILED" if self.tools.ci == self.RED else "PASS"
                        ended.add(verdict)
                        self.assertNotEqual((run.stands, run.step), ("working", step))
                        self.assertEqual(run.stands == "finished", verdict == "PASS", run.reason)
                        break
        self.assertEqual(ended, {"PASS", "FAILED"})
