import isolation  # noqa: F401
import contextlib
import fcntl
import fnmatch
import inspect
import io
import os
import select
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from board_fakes import run as saved_run  # noqa: E402
from github_fakes import DEPENDABOT, OWN, github, job  # noqa: E402
from workshop import __main__ as cli  # noqa: E402
from workshop import tick, tools, updates  # noqa: E402
from workshop.shell import ToolError, Unanswered  # noqa: E402
from workshop.doctor import up_to_date  # noqa: E402
from workshop.store import Store  # noqa: E402


class Updates(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.main, self.installed, self.store = root / "main", root / "installed", Store(root / "state")
        self.git(root, "init", "-q", "-b", "main", str(self.main))
        self.merge("First")
        self.git(root, "clone", "-q", str(self.main), str(self.installed))
        self.now = 1000.0

    def git(self, where, *argv):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *argv], cwd=where, check=True, capture_output=True)

    def merge(self, title):
        self.git(self.main, "commit", "-q", "--allow-empty", "-m", title)

    def install(self):
        self.git(self.installed, "fetch", "-q")
        self.git(self.installed, "checkout", "-q", "--detach", "origin/main")

    def look(self):
        with contextlib.redirect_stdout(io.StringIO()):
            updates.look(self.store, self.installed, lambda: self.now)
        return self.store.read(updates.STATE)["missing"]

    def test_it_lists_what_main_has_and_the_install_lacks(self):
        self.assertEqual(self.look(), [])
        self.merge("Second")
        self.merge("Third")
        self.now += updates.EVERY
        self.assertEqual(self.look(), ["Third", "Second"])

    def test_it_asks_github_once_a_day(self):
        with mock.patch("workshop.updates.missing", return_value=[]) as asked:
            self.look()
            self.now += updates.EVERY - 1
            self.look()
            self.assertEqual(asked.call_count, 1)
            self.now += 1
            self.look()
            self.assertEqual(asked.call_count, 2)

    def test_an_install_clears_it_without_waiting_a_day(self):
        self.merge("Second")
        self.assertEqual(self.look(), ["Second"])
        self.install()
        self.assertEqual(self.look(), [])

    def test_a_failed_look_keeps_the_last_answer_and_waits_a_day(self):
        self.merge("Second")
        self.look()
        self.main.rename(self.main.with_name("gone"))
        self.now += updates.EVERY
        self.assertEqual(self.look(), ["Second"])
        self.assertEqual(self.store.read(updates.STATE)["looked"], self.now)

    def test_doctor_warns_with_the_command_and_never_fails(self):
        self.assertEqual(up_to_date(self.installed).note, "")
        self.merge("Second")
        found = up_to_date(self.installed)
        self.assertTrue(found.ok)
        self.assertIn("warning: 1 behind main: Second", found.note)
        self.assertIn("To install: workshop update", found.note)
        self.assertNotIn("git ", found.note)
        self.main.rename(self.main.with_name("gone"))
        self.assertTrue(up_to_date(self.installed).skipped)


INSTALL = """#!/bin/sh
[ "$1" = "--check" ] && { [ -e "$LOG.drift" ] && exit 1; exit 0; }
[ -e "$LOG.silent-install-$(git rev-parse --short HEAD)" ] && exit 1
echo "install $(git rev-parse --short HEAD) $(git branch --show-current)" >> "$LOG"
[ -e "$LOG.fail-install-$(git rev-parse --short HEAD)" ] && echo "boom" >&2 && exit 1
exit 0
"""
DOCTOR = """#!/bin/sh
[ -e "$LOG.silent-doctor-$(git rev-parse --short HEAD)" ] && exit 1
echo "doctor $(git rev-parse --short HEAD) $*" >> "$LOG"
[ -e "$LOG.fail-doctor-$(git rev-parse --short HEAD)" ] && echo "FAIL thing: bad" && echo "ok   fine" && exit 1
exit 0
"""
GREEN = [{"name": "ci", "state": "SUCCESS", "link": ""}]


class Clone(unittest.TestCase):
    """A throwaway clone with a local origin and a stand-in install and doctor, never the real install."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.root, self.origin, self.clone, self.store = root, root / "origin", root / "installed", Store(root / "state")
        self.log = root / "log"
        env = mock.patch.dict(os.environ, {"LOG": str(self.log)})
        env.start()
        self.addCleanup(env.stop)
        self.git(root, "init", "-q", "-b", "main", str(self.origin))
        (self.origin / "plugins/workshop/bin").mkdir(parents=True)
        for path, text in (("install.sh", INSTALL), ("plugins/workshop/bin/workshop", DOCTOR)):
            (self.origin / path).write_text(text)
            (self.origin / path).chmod(0o755)
        self.git(self.origin, "add", ".")
        self.git(self.origin, "commit", "-q", "-m", "First")
        self.git(root, "clone", "-q", str(self.origin), str(self.clone))
        self.link = root / "workshop"
        self.link.symlink_to(self.clone / "plugins/workshop/bin/workshop")
        self.tools = mock.Mock()
        self.tools.agent_status.return_value = "idle"
        self.tools.commit_checks.return_value = GREEN
        self.first = self.head(self.clone)

    def git(self, where, *argv):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *argv], cwd=where, check=True, capture_output=True, text=True).stdout.strip()

    def head(self, where):
        return self.git(where, "rev-parse", "HEAD")

    def merge(self, title="Second"):
        self.git(self.origin, "commit", "-q", "--allow-empty", "-m", title)
        return self.git(self.origin, "rev-parse", "HEAD")

    def update(self):
        return updates.update(self.store, self.tools, self.clone, self.link, lambda: 5.0)

    def change(self, title="Second", **files):
        """A commit on origin that writes each file, or deletes it where its text is None."""
        for name, text in files.items():
            (self.origin / name).unlink() if text is None else (self.origin / name).write_text(text)
        self.git(self.origin, "add", "-A")
        return self.merge(title)

    def lines(self):
        return self.log.read_text().splitlines() if self.log.exists() else []



class Update(Clone):
    def refused(self, pattern):
        before = (self.head(self.clone), self.git(self.clone, "branch", "--show-current"), self.git(self.clone, "status", "--porcelain"))
        with self.assertRaisesRegex(ToolError, pattern):
            self.update()
        self.assertEqual((self.head(self.clone), self.git(self.clone, "branch", "--show-current"), self.git(self.clone, "status", "--porcelain")), before)
        self.assertEqual(self.lines(), [])

    def test_it_fast_forwards_to_the_commit_whose_checks_it_read_and_installs_it(self):
        new = self.merge()
        said = self.update()
        self.assertTrue(said.startswith(updates.INSTALLED))
        self.assertIn("Second", said)
        self.assertEqual((self.head(self.clone), self.git(self.clone, "branch", "--show-current")), (new, "main"))
        self.tools.commit_checks.assert_called_once_with(self.tools.commit_checks.call_args.args[0], new)
        self.assertEqual(self.lines(), [f"install {new[:7]} main", f"doctor {new[:7]} doctor --no-launch"])

    def test_a_commit_that_lands_after_the_checks_were_read_is_not_installed(self):
        read = self.merge()

        def reads(repo, sha):
            self.merge("Unchecked")
            return GREEN

        self.tools.commit_checks.side_effect = reads
        self.update()
        self.assertEqual(self.head(self.clone), read)
        self.assertIn(f"install {read[:7]} main", self.lines())

    def test_nothing_to_update_changes_nothing(self):
        said = self.update()
        self.assertIn("Nothing to update", said)
        self.assertEqual(self.lines(), [])
        self.tools.commit_checks.assert_not_called()

    def test_an_agent_of_any_run_at_work_stops_it_and_names_the_run(self):
        self.merge()
        self.store.save(saved_run("7", "parked", agent="a7", step_agent="s7"))
        self.tools.agent_status.side_effect = lambda name: "working" if name == "s7" else "idle"
        self.refused("r/7")
        self.tools.agent_status.side_effect = lambda name: "blocked"
        self.store.save(saved_run("8", "waiting", agent="a8", preparing=True))
        self.refused("r/")

    def test_a_finished_run_has_no_agent_to_ask_about(self):
        self.merge()
        self.store.save(saved_run("7", "done", agent="a7"))
        self.update()
        self.tools.agent_status.assert_not_called()

    def test_herdr_that_cannot_say_stops_it(self):
        self.merge()
        self.store.save(saved_run("7", "running", agent="a7"))
        self.tools.agent_status.side_effect = Unanswered("Can't tell whether agent a7 is there.")
        self.refused("Can't tell")

    def test_a_lock_held_by_a_tick_stops_it_at_once(self):
        self.merge()
        engine = mock.Mock(store=self.store, tools=self.tools)
        with (self.root / "lock").open("w") as held, mock.patch("workshop.updates.update") as update:
            fcntl.flock(held, fcntl.LOCK_EX)
            with self.assertRaisesRegex(ToolError, "lock"):
                cli.run_update(engine, self.root)
        update.assert_not_called()

    def test_a_red_or_running_or_missing_check_stops_it_and_names_the_check(self):
        self.merge()
        for state, pattern in (("FAILURE", "red check: lint"), ("IN_PROGRESS", "running check: lint")):
            self.tools.commit_checks.return_value = [*GREEN, {"name": "lint", "state": state, "link": ""}]
            self.refused(pattern)
        self.tools.commit_checks.return_value = []
        self.refused("no checks")
        self.tools.commit_checks.side_effect = ToolError("gh api failed: offline")
        self.refused("offline")

    def test_a_failed_dependabot_job_is_no_check_at_all(self):
        new = self.merge()
        self.tools.commit_checks.side_effect = lambda repo, sha: tools.Tools.commit_checks(None, repo, sha)
        runs = {1: DEPENDABOT, 2: OWN}
        with mock.patch("workshop.updates.github_repo", return_value="o/r"):
            with github({new: [job(1)]}, runs):
                self.refused("no checks")
            with github({new: [job(1), job(2, "test", "success")]}, runs):
                self.update()
        self.assertEqual(self.head(self.clone), new)

    def test_the_wrong_branch_a_detached_head_and_local_changes_stop_it(self):
        self.merge()
        (self.clone / "stray").write_text("x")
        self.refused("local changes")
        (self.clone / "stray").unlink()
        self.git(self.clone, "checkout", "-q", "-b", "other")
        self.refused("branch other")
        self.git(self.clone, "checkout", "-q", "--detach")
        self.refused(f"git -C {self.clone} checkout main")

    def test_a_main_with_commits_of_its_own_stops_it(self):
        self.merge()
        self.git(self.clone, "commit", "-q", "--allow-empty", "-m", "Mine")
        self.refused("commits of its own")

    def test_another_checkout_is_not_the_installed_copy(self):
        self.merge()
        self.link.unlink()
        self.link.symlink_to(self.origin / "plugins/workshop/bin/workshop")
        self.refused("isn't the installed workshop")

    def test_a_failed_install_goes_back_installs_the_old_commit_and_can_update_again(self):
        new = self.merge()
        (self.root / f"log.fail-install-{new[:7]}").write_text("")
        with self.assertRaisesRegex(ToolError, f"install of {new[:7]} failed: boom.*Went back to {self.first[:7]}"):
            self.update()
        self.assertEqual((self.head(self.clone), self.git(self.clone, "branch", "--show-current"), self.git(self.clone, "status", "--porcelain")), (self.first, "main", ""))
        self.assertEqual(self.lines(), [f"install {new[:7]} main", f"install {self.first[:7]} main"])
        self.assertEqual(self.store.read(updates.STATE), {})
        (self.root / f"log.fail-install-{new[:7]}").unlink()
        self.assertTrue(self.update().startswith(updates.INSTALLED))

    def test_a_failed_doctor_goes_back_and_gives_the_lines_that_failed(self):
        new = self.merge()
        (self.root / f"log.fail-doctor-{new[:7]}").write_text("")
        with self.assertRaisesRegex(ToolError, r"doctor failed on .*FAIL thing: bad\.(?!.*ok   fine).*Went back"):
            self.update()
        self.assertEqual((self.head(self.clone), self.git(self.clone, "branch", "--show-current")), (self.first, "main"))
        self.assertEqual(self.lines()[-1], f"install {self.first[:7]} main")

    def test_an_old_commit_that_cannot_install_either_is_said_with_both_commits(self):
        new = self.merge()
        for sha in (new, self.first):
            (self.root / f"log.fail-install-{sha[:7]}").write_text("")
        with self.assertRaisesRegex(ToolError, f"{self.first[:7]} installed nothing either.*{new[:7]}"):
            self.update()

    def test_the_notice_goes_at_once_after_an_update_and_stays_after_going_back(self):
        new = self.merge()
        self.store.write(updates.STATE, {"looked": 1.0, "head": self.first, "missing": ["Second"]})
        (self.root / f"log.fail-doctor-{new[:7]}").write_text("")
        with self.assertRaises(ToolError):
            self.update()
        self.assertEqual(self.store.read(updates.STATE)["missing"], ["Second"])
        (self.root / f"log.fail-doctor-{new[:7]}").unlink()
        self.update()
        self.assertEqual(self.store.read(updates.STATE), {"looked": 5.0, "head": new, "clone": new, "missing": []})
        with mock.patch("workshop.updates.missing") as asked:
            updates.look(self.store, self.clone, lambda: 6.0)
        asked.assert_not_called()

    def test_a_tag_named_origin_main_is_never_read_as_main(self):
        self.git(self.clone, "tag", "origin/main")
        new = self.merge()
        with contextlib.redirect_stdout(io.StringIO()):
            updates.look(self.store, self.clone, lambda: 9.0)
        self.assertEqual(self.store.read(updates.STATE)["missing"], ["Second"])
        self.assertIn("1 behind main: Second", up_to_date(self.clone, self.store).note)
        self.update()
        self.assertEqual(self.head(self.clone), new)

    def test_no_git_command_it_runs_matches_a_deny_rule(self):
        new = self.change(added="x")
        (self.root / f"log.fail-doctor-{new[:7]}").write_text("")
        held = self.clone / ".git/HEAD.lock"
        held.write_text("")
        seen, locales = [], []
        real_run, real_sub = updates.run, subprocess.run

        def run(*argv, **kwargs):
            seen.append(argv)
            if "merge" in argv:
                locales.append(kwargs["env"]["LC_ALL"])
            return real_run(*argv, **kwargs)

        def sub(argv, *rest, **kwargs):
            seen.append(tuple(argv))
            return real_sub(argv, *rest, **kwargs)

        with mock.patch("workshop.updates.run", run), mock.patch("subprocess.run", sub):
            with self.assertRaises(updates.Waiting):
                self.update()
            held.unlink()
            with self.assertRaises(ToolError):
                self.update()
        self.assertEqual(locales, ["C", "C"])  # a lock is known by the English words of git
        commands = [" ".join(argv) for argv in seen if argv[0] == "git"]
        for used in ("reset --keep", "read-tree -m -u"):
            self.assertTrue(any(used in command for command in commands), used)
        rules = [rule.removeprefix("Bash(").removesuffix(")") for rule in tools.DENY if rule.startswith("Bash(")]
        for command in commands:
            self.assertEqual([rule for rule in rules if fnmatch.fnmatchcase(command, rule)], [], command)

    def interrupted(self, new):
        real = updates.attempt

        def attempt(argv, *rest):
            if argv[-1].endswith("install.sh") and self.head(self.clone) == new:
                raise KeyboardInterrupt
            return real(argv, *rest)

        with mock.patch("workshop.updates.attempt", attempt), self.assertRaises(KeyboardInterrupt):
            self.update()

    def test_an_update_cut_off_mid_install_is_picked_up_by_the_next_run(self):
        self.merge("Second")
        self.update()
        new = self.merge("Third")
        self.interrupted(new)
        self.assertEqual(self.head(self.clone), new)
        self.assertTrue(self.update().startswith(updates.INSTALLED))
        self.assertEqual(self.lines()[-2:], [f"install {new[:7]} main", f"doctor {new[:7]} doctor --no-launch"])
        self.assertIn("Nothing to update", self.update())

    def test_a_going_back_that_fails_leaves_the_next_run_to_install_again(self):
        self.merge("Second")
        self.update()
        new = self.merge("Third")
        (self.root / f"log.fail-install-{new[:7]}").write_text("")
        real = updates.git

        def git(checkout, *argv):
            if argv[0] == "reset":
                raise ToolError("reset refused")
            return real(checkout, *argv)

        with mock.patch("workshop.updates.git", git), self.assertRaisesRegex(ToolError, "Going back .* failed too"):
            self.update()
        (self.root / f"log.fail-install-{new[:7]}").unlink()
        self.assertTrue(self.update().startswith(updates.INSTALLED))

    def test_a_copy_with_no_record_counts_as_installed_only_where_install_check_passes(self):
        new = self.merge()
        self.git(self.clone, "pull", "-q", "--ff-only")
        (self.root / "log.drift").write_text("")
        self.assertEqual(self.head(self.clone), new)
        self.assertTrue(self.update().startswith(updates.INSTALLED))
        (self.root / "log.drift").unlink()
        self.store.write(updates.INSTALLED_STATE, {})
        self.assertIn("Nothing to update", self.update())

    def test_a_silent_failure_of_the_install_the_doctor_or_the_reinstall_is_a_failure(self):
        new = self.merge()
        (self.root / f"log.silent-install-{new[:7]}").write_text("")
        with self.assertRaisesRegex(ToolError, f"install of {new[:7]} failed: install.sh exited 1.*Went back"):
            self.update()
        (self.root / f"log.silent-install-{new[:7]}").unlink()
        (self.root / f"log.silent-doctor-{new[:7]}").write_text("")
        with self.assertRaisesRegex(ToolError, f"doctor failed on {new[:7]}: workshop exited 1.*Went back"):
            self.update()
        (self.root / f"log.silent-install-{self.first[:7]}").write_text("")
        with self.assertRaisesRegex(ToolError, f"{self.first[:7]} installed nothing either: install.sh exited 1"):
            self.update()

    def test_a_clone_put_back_by_hand_is_behind_even_where_the_record_says_main(self):
        new = self.merge()
        self.update()
        self.git(self.clone, "reset", "--hard", "-q", self.first)
        self.assertTrue(self.update().startswith(updates.INSTALLED))
        self.assertEqual(self.head(self.clone), new)

    def test_a_failed_update_goes_back_to_the_commit_the_clone_came_from_not_the_older_record(self):
        second = self.merge("Second")
        self.update()
        third = self.merge("Third")
        self.git(self.clone, "pull", "-q", "--ff-only")
        self.assertEqual(self.head(self.clone), third)
        fourth = self.merge("Fourth")
        (self.root / f"log.fail-install-{fourth[:7]}").write_text("")
        with self.assertRaisesRegex(ToolError, f"Went back to {third[:7]}"):
            self.update()
        self.assertEqual((self.head(self.clone), second == third), (third, False))

    def test_the_look_and_the_doctor_see_a_cut_off_install_and_the_board_offers_u(self):
        self.merge("Second")
        self.update()
        new = self.merge("Third")
        self.interrupted(new)
        self.assertEqual(self.head(self.clone), new)
        with contextlib.redirect_stdout(io.StringIO()):
            updates.look(self.store, self.clone, lambda: 9.0)
        self.assertEqual(self.store.read(updates.STATE)["missing"], ["Third"])
        found = up_to_date(self.clone, self.store)
        self.assertIn("1 behind main: Third", found.note)
        self.assertIn("workshop update", found.note)
        self.assertEqual(updates.since(self.store, self.clone), self.store.read(updates.INSTALLED_STATE)["commit"])

    def test_a_first_update_cut_off_with_no_record_still_goes_back_to_the_commit_it_started_from(self):
        new = self.merge()
        self.assertEqual(self.store.read(updates.INSTALLED_STATE), {})
        self.interrupted(new)
        (self.root / f"log.fail-install-{new[:7]}").write_text("")
        with self.assertRaisesRegex(ToolError, f"Went back to {self.first[:7]}"):
            self.update()
        self.assertEqual(self.head(self.clone), self.first)

    def test_the_look_sees_a_first_update_cut_off_with_no_record(self):
        new = self.merge()
        self.interrupted(new)
        self.assertEqual(updates.since(self.store, self.clone), self.first)

    def test_a_failed_update_after_a_cut_off_one_goes_back_to_the_last_full_install_not_the_cut_off_commit(self):
        self.merge("Second")
        self.update()
        full = self.head(self.clone)
        third = self.merge("Third")
        self.interrupted(third)
        fourth = self.merge("Fourth")
        (self.root / f"log.fail-install-{fourth[:7]}").write_text("")
        with self.assertRaisesRegex(ToolError, f"Went back to {full[:7]}"):
            self.update()
        self.assertEqual(self.head(self.clone), full)

    def test_tick_sample_and_advance_never_run_an_update(self):
        source = Path(cli.__file__).read_text()
        self.assertEqual(source.count("updates.update("), 1)
        self.assertEqual(source.count("run_update("), 2)
        package = Path(updates.__file__).parent
        callers = {path.name: path.read_text().count("updates.update(") for path in package.rglob("*.py")}
        self.assertEqual({name: count for name, count in callers.items() if count}, {"__main__.py": 1, "install.py": 1})
        for source in (inspect.getsource(tick.timed_tick), (package / "tick.py").read_text()):
            self.assertEqual(source.count('having("tick_last")'), 1)  # timed_tick alone, so sample and advance never install

    def test_a_command_past_its_limit_ends_with_all_it_started(self):
        os.mkfifo(self.root / "held")
        held = os.open(self.root / "held", os.O_RDONLY | os.O_NONBLOCK)
        self.addCleanup(os.close, held)
        said = updates.attempt(["sh", "-c", "exec 3>held; echo started >&3; sleep 30 & wait"], self.root, 1)
        self.assertIn("timed out", said)
        self.assertEqual(os.read(held, 100), b"started\n")
        # The pipe reads as ended only once every process that holds it is gone.
        self.assertTrue(select.select([held], [], [], 5)[0], "the child is still running")


class CodeMoved(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_a_command_that_waited_for_the_lock_stops_once_the_code_changed(self):
        done = []
        with mock.patch("workshop.launch.STARTED", "old"), mock.patch("workshop.launch.code_commit", return_value="new"):
            self.assertFalse(cli.locked(self.root, lambda: done.append(1)))
            with self.assertRaisesRegex(ToolError, "updated while this waited"):
                cli.waited(self.root, lambda: done.append(1))
        self.assertEqual(done, [])

    def test_an_update_that_went_back_leaves_the_code_as_it_was_so_the_command_runs(self):
        done = []
        with mock.patch("workshop.launch.STARTED", "old"), mock.patch("workshop.launch.code_commit", return_value="old"):
            self.assertTrue(cli.locked(self.root, lambda: done.append(1)))
        self.assertEqual(done, [1])

    def test_a_save_after_an_act_already_done_runs_whatever_the_code(self):
        done = []
        with mock.patch("workshop.launch.STARTED", "old"), mock.patch("workshop.launch.code_commit", return_value="new"):
            cli.waited(self.root, lambda: done.append(1), saving=True)
        self.assertEqual(done, [1])

    def test_a_review_posted_across_an_update_is_still_recorded_and_left(self):
        from workshop import finishing

        engine = mock.MagicMock()
        engine.source_for.return_value.action = "none"
        engine.source_for.return_value.standing.return_value = {"failing": False, "copilot": 0}
        run = mock.Mock(repo="r", key="pr-7", pr="https://x/pull/7", claimed=True)
        with (
            mock.patch("workshop.launch.STARTED", "old"),
            mock.patch("workshop.launch.code_commit", return_value="new"),
            mock.patch.object(finishing, "post_review", return_value=0),
            mock.patch.object(finishing, "refresh_soon"),
            mock.patch.object(finishing, "chat_of", return_value=None),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(finishing.finish_review(engine, run, "/w", {"repos": {"r": {}}}, self.root), 0)
        engine.posted.assert_called_once()
        engine.leave.assert_called_once()


if __name__ == "__main__":
    unittest.main()
