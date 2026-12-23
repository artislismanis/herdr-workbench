import isolation  # noqa: F401
import contextlib
import fcntl
import io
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
from workshop.shell import Offline, ToolError  # noqa: E402


class TickInstall(Clone):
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
            with mock.patch("workshop.tick.score", lambda *a: fcntl.flock(held, fcntl.LOCK_EX)):
                self.tick()
            self.assertEqual((self.head(self.clone), self.lines(), self.told()), (self.first, [], []))
        self.tick()
        self.assertEqual(self.head(self.clone), new)

    def test_an_agent_at_work_stops_an_update_but_not_the_tick(self):
        new = self.merge()
        self.store.save(saved_run("7", "parked", agent="a7"))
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
