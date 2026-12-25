import isolation  # noqa: F401
import contextlib
import fcntl
import io
import itertools
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from board_fakes import run as saved_run  # noqa: E402
from fakes import FakeSource, FakeThrottle, FakeTools  # noqa: E402
from test_updates import GREEN, Clone  # noqa: E402
from workshop import launch, tick, updates  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.features import install  # noqa: E402
from workshop.shell import Offline, ToolError  # noqa: E402


class Ticking(Clone):
    """A timed tick on a throwaway clone. The work on runs is a stand-in."""

    def setUp(self):
        super().setUp()
        self.fake = FakeTools(self.root)
        self.fake.commit_checks = mock.Mock(return_value=GREEN)
        self.engine = Engine(self.fake, self.store, lambda run: FakeSource(), FakeThrottle(), lambda: 1000.0)
        self.store.root.mkdir(exist_ok=True)
        self.work = mock.Mock()
        for where, name, value in ((updates, "CHECKOUT", self.clone), (updates, "LINK", self.link), (tick, "read_limits", mock.Mock()), (tick, "tick", self.work)):
            patcher = mock.patch.object(where, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def tick(self, act=("install",)):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            tick.timed_tick(self.engine, {"repos": {}, "lead": {"act": list(act)}}, self.store.root)
        return out.getvalue()

    def told(self):
        return list(zip(self.fake.notes, getattr(self.fake, "bodies", [])))

    def failures(self):
        return [e["reason"] for e in self.store.history() if e["type"] == "check_failed"]

    def state(self):
        return self.head(self.clone), self.git(self.clone, "branch", "--show-current"), self.git(self.clone, "status", "--porcelain")


class TickInstall(Ticking):
    def test_it_installs_a_new_main_whose_checks_passed(self):
        new = self.merge()
        self.tick()
        self.assertEqual(self.head(self.clone), new)
        self.assertEqual(self.lines(), [f"install {new[:7]} main", f"doctor {new[:7]} doctor --no-launch"])
        self.assertEqual((self.told(), self.failures()), ([], []))

    def test_without_the_word_it_neither_fetches_nor_installs(self):
        self.merge()
        for act in ((), ("land", "merge")):
            self.tick(act)
        self.assertEqual(self.git(self.clone, "rev-parse", "origin/main"), self.first)
        self.assertEqual(self.lines(), [])
        self.fake.commit_checks.assert_not_called()
        self.assertEqual(launch.bad_lead({"lead": {"act": ["install"]}}), "")

    def test_a_clone_pulled_by_hand_is_not_installed_again(self):
        self.store.write(updates.INSTALLED_STATE, {"commit": self.first})
        self.merge()
        self.git(self.clone, "pull", "-q", "--ff-only")
        self.tick()
        self.assertEqual(self.lines(), [])
        self.fake.commit_checks.assert_not_called()

    def test_a_fetch_that_hangs_is_ended_and_tried_again(self):
        new = self.merge()
        self.git(self.clone, "config", "remote.origin.uploadpack", "sleep 30; git-upload-pack")
        with mock.patch.object(updates, "FETCH_SECONDS", 1):
            said = self.tick()
        self.assertIn("ran past 1 seconds", said)
        self.assertEqual((self.head(self.clone), self.told(), self.failures()), (self.first, [], []))
        self.git(self.clone, "config", "--unset", "remote.origin.uploadpack")
        self.tick()
        self.assertEqual(self.head(self.clone), new)

    def test_it_comes_after_the_rest_of_the_tick_and_holds_the_lock(self):
        self.merge()
        seen = []
        self.fake.commit_checks.side_effect = lambda *a: seen.append(("install", launch.locked(self.store.root, lambda: None))) or GREEN
        with mock.patch("workshop.tick.poll", lambda *a: seen.append("poll")), mock.patch("workshop.tick.sync_checkouts", lambda *a: seen.append("sync")), mock.patch("workshop.tick.score", lambda *a: seen.append("score")):
            self.tick()
        self.assertEqual(seen, ["poll", "sync", "score", ("install", False)])

    def test_a_lock_another_command_has_leaves_it_to_the_next_tick(self):
        new = self.merge()
        with (self.store.root / "lock").open("w") as held:
            with mock.patch("workshop.tick.score", lambda *a: fcntl.flock(held, fcntl.LOCK_EX)), mock.patch.object(install, "TICK_WAIT", 0):
                self.tick()
            self.assertEqual((self.head(self.clone), self.lines(), self.told()), (self.first, [], []))
        self.tick()
        self.assertEqual(self.head(self.clone), new)

    def test_an_agent_at_work_stops_an_update_but_not_the_tick(self):
        new = self.merge()
        self.store.save(saved_run("7", "stop", agent="a7"))
        self.fake.statuses["a7"] = "working"
        with self.assertRaisesRegex(ToolError, "agent at work"):
            updates.update(self.store, self.fake, self.clone, self.link)
        self.tick()
        self.assertEqual(self.head(self.clone), new)

    def test_a_tick_that_fails_on_a_repo_still_installs(self):
        new = self.merge()
        self.work.side_effect = ToolError("no such repo")
        with self.assertRaisesRegex(ToolError, "no such repo"):
            self.tick()
        self.assertEqual(self.head(self.clone), new)

    def test_an_error_ahead_of_the_lock_still_installs_and_still_raises(self):
        for step in ("read_limits", "warm_work_items", "warm_watched", "look_outcomes", "consult_lead", "check_chat"):
            with self.subTest(step):
                new = self.merge(step)
                with mock.patch.object(tick, step, side_effect=ToolError(f"{step} broke")), self.assertRaisesRegex(ToolError, f"{step} broke"):
                    self.tick()
                self.assertEqual(self.head(self.clone), new)

    def test_a_local_tag_named_origin_main_is_never_installed(self):
        self.git(self.origin, "checkout", "-q", "-b", "side")
        tagged = self.merge("Never merged")
        self.git(self.origin, "checkout", "-q", "main")
        new = self.merge()
        self.git(self.clone, "fetch", "-q", "origin", "side")
        self.git(self.clone, "tag", "origin/main", tagged)
        self.tick()
        self.assertEqual(self.head(self.clone), new)

    def test_a_tag_named_main_on_origin_does_not_hide_the_branch(self):
        self.git(self.origin, "tag", "main")
        new = self.merge()
        self.tick()
        self.assertEqual(self.head(self.clone), new)

    def waits_on(self, lock, new):
        """A locked tick that only waits, then an open one that installs the same commit."""
        before, held = self.state(), self.clone / ".git" / lock
        held.write_text("")
        said = self.tick()
        self.assertIn(lock, said)
        self.assertEqual((self.state(), self.told(), self.failures()), (before, [], []))
        self.assertEqual(self.store.read(install.STATE), {})
        held.unlink()
        self.tick()
        self.assertEqual(self.head(self.clone), new)

    def test_a_locked_index_is_a_wait(self):
        self.waits_on("index.lock", self.merge())

    def test_a_locked_branch_is_a_wait_that_leaves_no_local_changes(self):
        for lock in ("HEAD.lock", "refs/heads/main.lock"):
            with self.subTest(lock):
                self.change(f"Before {lock}", edited=f"1 {lock}", deleted="1", **({"added": None} if (self.origin / "added").exists() else {}))
                self.tick()
                self.waits_on(lock, self.change(edited=f"2 {lock}", deleted=None, added="2"))

    def test_a_lock_with_a_staged_change_claims_no_moved_files(self):
        locks = ("index.lock", "ORIG_HEAD.lock", "HEAD.lock", "refs/heads/main.lock")
        for number, (name, staged) in enumerate(itertools.product(locks, ("mine", "theirs"))):
            with self.subTest(lock=name, staged=staged):
                self.fake.commit_checks.side_effect = None
                self.change(f"Before {number}", mine=f"1 {number}", theirs=f"1 {number}")
                self.tick()
                new = self.change(theirs=f"2 {number}")
                head, told, lock = self.head(self.clone), len(self.told()), self.clone / ".git" / name

                def stages(*asked):
                    (self.clone / staged).write_text("edited by a person")
                    self.git(self.clone, "add", staged)
                    lock.write_text("")
                    return GREEN

                self.fake.commit_checks.side_effect = stages
                self.tick()
                self.assertEqual((self.head(self.clone), self.git(self.clone, "status", "--porcelain")), (head, f"M  {staged}"))
                self.assertEqual((self.clone / staged).read_text(), "edited by a person")
                bodies = [body for _, body in self.told()[told:]]
                # git stops on the edit before it gets to the lock of the branch
                stopped_by_edit = staged == "theirs" and name in ("HEAD.lock", "refs/heads/main.lock")
                if stopped_by_edit:
                    (body,) = bodies
                    self.assertIn("would be overwritten", body)
                    self.assertNotIn("The files are at", body)
                else:
                    self.assertEqual(bodies, [])
                lock.unlink()
                self.git(self.clone, "read-tree", "--reset", "-u", "HEAD")
                self.fake.commit_checks.side_effect = None
                self.tick()
                self.assertEqual(self.head(self.clone), head if stopped_by_edit else new)

    def merge_runs(self, merge=None, after_undo=None):
        """A tick whose merge runs `merge` first, and whose undo of it runs `after_undo` last."""
        real = updates.run

        def run(*argv, **kwargs):
            if "merge" in argv and merge:
                merge()
            said = real(*argv, **kwargs)
            if "read-tree" in argv and after_undo:
                after_undo()
            return said

        with mock.patch.object(updates, "run", run):
            self.tick()

    def test_a_pull_by_hand_during_the_merge_keeps_its_files(self):
        new = self.change(added="x")

        def pulled():
            self.git(self.clone, "merge", "-q", "--ff-only", new)
            raise ToolError("git -C failed: fatal: Unable to create 'index.lock': File exists.")

        self.merge_runs(pulled)
        self.assertEqual((self.state(), self.told()), ((new, "main", ""), []))

    def test_a_head_that_moves_during_the_undo_is_told(self):
        new = self.change(added="x")
        lock = self.clone / ".git/HEAD.lock"
        lock.write_text("")

        def moved():
            lock.unlink()
            self.git(self.clone, "update-ref", "HEAD", new)

        self.merge_runs(after_undo=moved)
        ((_, body),) = self.told()
        self.assertIn("HEAD moved", body)

    def test_an_undo_that_stays_locked_says_where_the_files_are(self):
        new = self.change(added="x")
        (self.clone / ".git/HEAD.lock").write_text("")
        real = updates.run

        def run(*argv, **kwargs):
            if "read-tree" in argv:
                (self.clone / ".git/index.lock").write_text("")
            return real(*argv, **kwargs)

        with mock.patch.object(updates, "run", run), mock.patch.object(updates, "UNDO_TRIES", 2, create=True):
            self.tick()
        ((_, body),) = self.told()
        self.assertIn(f"The files are at {new[:7]}", body)
        self.assertEqual(self.store.read(install.STATE)["failed"], new)

    def test_a_lock_does_not_forget_an_install_that_was_cut_off(self):
        cut = self.merge("Cut off")
        self.git(self.clone, "pull", "-q", "--ff-only")
        record = {"commit": self.first, "trying": cut}
        self.store.write(updates.INSTALLED_STATE, record)
        self.merge("Newer")
        (self.clone / ".git/index.lock").write_text("")
        self.tick()
        self.assertEqual(self.store.read(updates.INSTALLED_STATE), record)

    def test_a_merge_that_fails_on_no_lock_is_told_once_and_left_alone(self):
        new = self.change(**{"uv.lock": "x"})
        # In the way only after the look for local changes, so the merge itself fails.
        self.fake.commit_checks.side_effect = lambda *asked: (self.clone / "uv.lock").write_text("kept") and GREEN
        self.tick()
        self.tick()
        self.assertEqual((self.head(self.clone), len(self.told()), len(self.failures())), (self.first, 1, 1))
        self.assertEqual(self.store.read(install.STATE)["failed"], new)
        self.assertEqual((self.clone / "uv.lock").read_text(), "kept")

    def test_a_failed_install_or_doctor_is_told_once_and_only_a_newer_commit_is_tried(self):
        for step, reason in (("install", "install of {} failed: boom"), ("doctor", "doctor failed on {}: FAIL thing: bad")):
            with self.subTest(step):
                new = self.merge(f"Bad {step}")
                (self.root / f"log.fail-{step}-{new[:7]}").write_text("")
                told, failed = len(self.told()), len(self.failures())
                self.tick()
                self.assertEqual(self.state(), (self.first, "main", ""))
                title, body = self.told()[-1]
                self.assertIn(f"{new[:7]} wasn't installed", title)
                self.assertIn(reason.format(new[:7]), body)
                self.assertIn(reason.format(new[:7]), self.failures()[-1])
                lines = self.lines()
                self.tick()
                self.assertEqual((self.lines(), len(self.told()), len(self.failures())), (lines, told + 1, failed + 1))
        newer = self.merge("Fixed")
        self.tick()
        self.assertEqual(self.head(self.clone), newer)

    def test_a_tick_killed_while_going_back_leaves_the_commit_alone(self):
        new = self.merge()
        (self.root / f"log.fail-install-{new[:7]}").write_text("")
        real = updates.attempt

        def attempt(argv, *rest):
            if self.head(self.clone) == self.first:
                raise KeyboardInterrupt
            return real(argv, *rest)

        self.store.write(updates.INSTALLED_STATE, {"commit": self.first})
        with mock.patch("workshop.updates.attempt", attempt), self.assertRaises(KeyboardInterrupt):
            self.tick()
        lines = self.lines()
        self.tick()
        self.assertEqual((self.head(self.clone), self.lines(), self.told()), (self.first, lines, []))

    def test_checks_not_passed_and_github_offline_are_a_wait(self):
        new = self.merge()
        for name, checks in (("red", [{"name": "ci", "state": "FAILURE", "link": ""}]), ("running", [{"name": "ci", "state": "IN_PROGRESS", "link": ""}]), ("missing", []), ("offline", Offline("gh api failed: no such host"))):
            with self.subTest(name):
                self.fake.commit_checks.side_effect = [checks]
                self.tick()
                self.assertEqual((self.state(), self.lines(), self.told(), self.failures()), ((self.first, "main", ""), [], [], []))
        self.fake.commit_checks.side_effect = None
        self.tick()
        self.assertEqual(self.head(self.clone), new)

    def test_a_clone_that_cannot_be_moved_is_told_once_and_left_as_it_is(self):
        cases = (
            ("local changes", lambda: (self.clone / "stray").write_text("x")),
            ("on branch other", lambda: ((self.clone / "stray").unlink(), self.git(self.clone, "checkout", "-q", "-b", "other"))),
            ("commits of its own", lambda: (self.git(self.clone, "checkout", "-q", "main"), self.git(self.clone, "commit", "-q", "--allow-empty", "-m", "Mine"))),
        )
        for told, (reason, spoil) in enumerate(cases, 1):
            with self.subTest(reason):
                new = self.merge(reason)
                spoil()
                before = self.state()
                self.tick()
                self.tick()
                self.assertEqual((self.state(), self.lines(), len(self.told()), len(self.failures())), (before, [], told, told))
                title, body = self.told()[-1]
                self.assertIn(new[:7], title)
                self.assertIn(reason, body)


if __name__ == "__main__":
    unittest.main()
