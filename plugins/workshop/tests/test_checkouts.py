import isolation  # noqa: F401
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import checkouts  # noqa: E402
from workshop.engine_landing import Landing  # noqa: E402
from workshop.shell import run  # noqa: E402
from workshop.store import Store  # noqa: E402
from workshop.tools import Tools  # noqa: E402


def git(where, *argv):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *argv], cwd=where, check=True, capture_output=True)


class Checkouts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.now = 10 * checkouts.EVERY
        self.origin, self.other = self.root / "origin.git", self.root / "other"
        git(self.root, "init", "-q", "--bare", "-b", "main", str(self.origin))
        git(self.root, "clone", "-q", str(self.origin), str(self.other))
        self.push("First")
        self.repos = {"r": self.clone("r")}
        self.engine = mock.Mock(store=Store(self.root / "state"), tools=Tools(), clock=lambda: self.now)
        self.engine.tools.notify = mock.Mock()
        self.cfg = {"repos": {name: {"path": str(path)} for name, path in self.repos.items()}}
        self.sync()

    def clone(self, name):
        path = self.root / name
        git(self.root, "clone", "-q", str(self.origin), str(path))
        return path

    def push(self, title):
        (self.other / title).write_text(title, encoding="utf-8")
        git(self.other, "add", "-A")
        git(self.other, "commit", "-q", "-m", title)
        git(self.other, "push", "-q", "origin", "HEAD:main")

    def head(self, path=None):
        return run("git", "-C", str(path or self.repos["r"]), "rev-parse", "HEAD").strip()

    def sync(self, later=checkouts.EVERY):
        self.now += later
        checkouts.sync_checkouts(self.engine, self.cfg)

    def logged(self, kind):
        return [e for e in self.engine.store.history() if e.get("held_as", e["type"]) == kind]

    def test_a_clean_checkout_behind_github_ends_at_its_commit_with_its_files(self):
        self.push("Second")
        self.sync()
        self.assertEqual(self.head(), run("git", "-C", str(self.origin), "rev-parse", "main").strip())
        self.assertTrue((self.repos["r"] / "Second").exists())

    def test_each_move_logs_the_branch_and_both_commits_and_a_level_repo_logs_nothing(self):
        was = self.head()
        self.sync()
        self.assertEqual(self.logged("checkout_moved"), [])
        self.push("Second")
        self.sync()
        (moved,) = self.logged("checkout_moved")
        self.assertEqual((moved["repo"], moved["key"], moved["branch"], moved["was"], moved["now"]), ("r", "checkout", "main", was, self.head()))

    def test_a_merge_makes_the_repo_due_before_the_hour_and_only_once(self):
        self.push("Second")
        self.sync(later=60)
        self.assertNotIn("Second", [p.name for p in self.repos["r"].iterdir()])
        checkouts.mark_merged(self.engine.store, "r", self.now)
        self.sync(later=60)
        self.assertTrue((self.repos["r"] / "Second").exists())
        self.push("Third")
        self.sync(later=60)
        self.assertFalse((self.repos["r"] / "Third").exists())

    def test_without_a_merge_a_repo_is_fetched_once_an_hour(self):
        with mock.patch("workshop.checkouts.fetch", return_value="") as fetched:
            for later in (60, 60, checkouts.EVERY):
                self.sync(later=later)
        self.assertEqual(fetched.call_count, 1)

    def test_a_commit_pushed_from_elsewhere_arrives_once_the_hour_is_up(self):
        self.push("Second")
        self.sync(later=checkouts.EVERY - 1)
        self.sync(later=1)
        self.assertTrue((self.repos["r"] / "Second").exists())

    def test_another_branch_or_a_detached_head_leaves_everything_as_it_was(self):
        path = self.repos["r"]
        main = self.head()
        for how in (("checkout", "-q", "-b", "topic"), ("checkout", "-q", "--detach")):
            git(path, *how)
            before = self.head()
            self.push(f"P{how[-1]}")
            self.sync()
            self.assertEqual(self.head(), before)
            self.assertEqual(run("git", "-C", str(path), "rev-parse", "main").strip(), main)

    def test_edits_staged_files_and_untracked_files_leave_the_checkout_alone(self):
        path = self.repos["r"]
        for name, how in (("First", lambda: (path / "First").write_text("edit")), ("staged", lambda: (path / "staged").write_text("s") or git(path, "add", "staged")), ("fresh", lambda: (path / "fresh").write_text("u"))):
            how()
            before = self.head()
            self.push(f"New{name}")
            self.sync()
            self.assertEqual(self.head(), before, name)
            git(path, "stash", "-u", "-q") if name != "fresh" else (path / "fresh").unlink()
            git(path, "reset", "-q", "--hard")

    def test_an_ignored_file_that_a_new_commit_adds_is_never_overwritten_and_its_name_is_said_once(self):
        path = self.repos["r"]
        (path / ".gitignore").write_text(".env\n")
        git(path, "add", ".gitignore")
        git(path, "commit", "-q", "-m", "ignore")
        git(path, "push", "-q", "origin", "HEAD:main")
        git(self.other, "pull", "-q", "origin", "main")
        (path / ".env").write_text("secret")
        (self.other / ".env").write_text("theirs")
        git(self.other, "add", "-f", ".env")
        git(self.other, "commit", "-q", "-m", "env")
        git(self.other, "push", "-q", "origin", "HEAD:main")
        before = self.head()
        self.sync()
        self.sync()
        self.assertEqual((self.head(), (path / ".env").read_text()), (before, "secret"))
        self.assertEqual([e["reason"] for e in self.logged("checkout_left")], ["has ignored files that new commits add"])
        self.assertIn(".env", self.engine.tools.notify.call_args.args[1])
        self.assertEqual(self.engine.tools.notify.call_count, 1)

    def test_an_ignored_file_that_a_new_commit_adds_by_rename_is_never_overwritten(self):
        path = self.repos["r"]
        (path / ".gitignore").write_text(".env\n")
        git(path, "add", ".gitignore")
        git(path, "commit", "-q", "-m", "ignore")
        git(path, "push", "-q", "origin", "HEAD:main")
        git(self.other, "pull", "-q", "origin", "main")
        (self.other / "env.example").write_text("".join(f"KEY{i}=value{i}\n" for i in range(20)))
        git(self.other, "add", "env.example")
        git(self.other, "commit", "-q", "-m", "template")
        git(self.other, "push", "-q", "origin", "HEAD:main")
        self.sync()
        (path / ".env").write_text("secret")
        git(self.other, "mv", "env.example", ".env")
        git(self.other, "commit", "-q", "-m", "rename")
        git(self.other, "push", "-q", "origin", "HEAD:main")
        before = self.head()
        self.sync()
        self.assertEqual((self.head(), (path / ".env").read_text()), (before, "secret"))
        self.assertEqual([e["reason"] for e in self.logged("checkout_left")], ["has ignored files that new commits add"])

    def ignored_then_incoming(self, pattern, local, incoming):
        path = self.repos["r"]
        (path / ".gitignore").write_text(pattern + "\n")
        git(path, "add", ".gitignore")
        git(path, "commit", "-q", "-m", "ignore")
        git(path, "push", "-q", "origin", "HEAD:main")
        git(self.other, "pull", "-q", "origin", "main")
        (path / local).parent.mkdir(parents=True, exist_ok=True)
        (path / local).write_text("mine")
        (self.other / incoming).parent.mkdir(parents=True, exist_ok=True)
        (self.other / incoming).write_text("theirs")
        git(self.other, "add", "-f", incoming)
        git(self.other, "commit", "-q", "-m", "incoming")
        git(self.other, "push", "-q", "origin", "HEAD:main")
        before = self.head()
        self.sync()
        self.assertEqual((self.head(), (path / local).read_text()), (before, "mine"))
        self.assertEqual([e["reason"] for e in self.logged("checkout_left")], ["has ignored files that new commits add"])

    def test_an_ignored_file_is_kept_when_a_new_commit_adds_a_path_inside_it(self):
        self.ignored_then_incoming("config", "config", "config/a")

    def test_an_ignored_folder_is_kept_when_a_new_commit_adds_a_file_in_its_place(self):
        self.ignored_then_incoming("logs/", "logs/a.log", "logs")

    def test_a_name_with_a_non_english_letter_is_said_as_itself(self):
        self.ignored_then_incoming("*.env", "žļ.env", "žļ.env")
        self.assertIn("žļ.env", self.engine.tools.notify.call_args.args[1])

    def test_commits_that_are_not_on_github_leave_it_alone_with_or_without_new_ones_there(self):
        path = self.repos["r"]
        git(path, "commit", "-q", "--allow-empty", "-m", "local")
        before = self.head()
        self.sync()
        self.assertEqual((self.head(), self.logged("checkout_left")), (before, []))
        self.push("Second")
        self.sync()
        self.assertEqual(self.head(), before)
        self.assertEqual(len(self.logged("checkout_left")), 1)

    def test_a_reason_is_said_once_whatever_else_changes_and_a_new_reason_is_said_again(self):
        path = self.repos["r"]
        (path / "First").write_text("edit")
        self.push("Second")
        self.sync()
        (path / "other").write_text("more")
        self.push("Third")
        self.sync()
        self.assertEqual([e["reason"] for e in self.logged("checkout_left")], ["has edits"])
        self.assertEqual(self.engine.tools.notify.call_count, 1)
        self.assertIn("r", self.engine.tools.notify.call_args.args[0])
        git(path, "checkout", "-q", "-b", "topic")
        self.sync()
        self.assertEqual([e["reason"] for e in self.logged("checkout_left")], ["has edits", "on branch topic"])
        self.assertEqual(self.engine.tools.notify.call_count, 2)

    def test_the_same_reason_is_said_again_after_the_checkout_was_level(self):
        path = self.repos["r"]
        (path / "First").write_text("edit")
        self.push("Second")
        self.sync()
        git(path, "checkout", "-q", "--", ".")
        self.sync()
        self.assertEqual(len(self.logged("checkout_left")), 1)
        (path / "First").write_text("edit")
        self.push("Third")
        self.sync()
        self.assertEqual(len(self.logged("checkout_left")), 2)

    def test_nothing_to_pull_gives_no_notice_and_no_event(self):
        git(self.repos["r"], "checkout", "-q", "-b", "topic")
        self.sync()
        self.assertEqual((self.logged("checkout_left"), self.engine.tools.notify.call_count), ([], 0))

    def test_the_commands_it_runs_never_pull_rebase_stash_reset_or_update_a_ref_and_merge_only_ff(self):
        seen = []
        real = checkouts.run

        def record(*argv, **kwargs):
            seen.append(argv)
            return real(*argv, **kwargs)

        self.push("Second")
        with mock.patch("workshop.checkouts.run", side_effect=record):
            self.sync()
        verbs = {next(word for word in argv[3:] if not word.startswith("-") and word not in ("core.hooksPath=/dev/null",)) for argv in seen}
        self.assertTrue({"fetch", "merge"} <= verbs)
        self.assertFalse(verbs & {"pull", "rebase", "stash", "reset", "update-ref"})
        for argv in seen:
            if "merge" in argv:
                self.assertIn("--ff-only", argv)

    def test_a_failing_remote_and_a_hanging_one_hold_the_others_up_for_no_longer_than_their_limit(self):
        self.repos["bad"], self.repos["slow"] = self.clone("bad"), self.clone("slow")
        git(self.repos["bad"], "remote", "set-url", "origin", str(self.root / "nowhere"))
        git(self.repos["slow"], "config", "protocol.ext.allow", "always")
        git(self.repos["slow"], "remote", "set-url", "origin", "ext::sh -c 'sleep 30'")
        self.cfg["repos"] = {name: {"path": str(path)} for name, path in self.repos.items()}
        self.push("Second")
        with mock.patch.object(checkouts, "FETCH_LIMIT", 1):
            self.sync()
            self.sync(later=60)
        self.assertTrue((self.repos["r"] / "Second").exists())
        reasons = {(e["repo"], e["key"]) for e in self.logged("check_failed")}
        self.assertEqual(reasons, {("bad", "checkout"), ("slow", "checkout")})
        self.assertEqual(len(self.logged("check_failed")), 2)

    def test_a_failed_fetch_waits_for_the_hour_and_logs_once_until_one_works(self):
        git(self.repos["r"], "remote", "set-url", "origin", str(self.root / "nowhere"))
        self.sync()
        self.sync()
        self.assertEqual(len(self.logged("check_failed")), 1)
        git(self.repos["r"], "remote", "set-url", "origin", str(self.origin))
        self.sync()
        git(self.repos["r"], "remote", "set-url", "origin", str(self.root / "nowhere"))
        self.sync()
        self.assertEqual(len(self.logged("check_failed")), 2)

    def test_a_refused_fast_forward_leaves_the_checkout_logs_one_failure_and_says_nothing(self):
        self.push("Second")
        before = self.head()
        (self.repos["r"] / ".git" / "index.lock").write_text("")
        self.sync()
        self.sync()
        self.assertEqual(self.head(), before)
        self.assertEqual(len(self.logged("check_failed")), 1)
        self.assertEqual(self.engine.tools.notify.call_count, 0)

    def test_a_repo_with_no_origin_or_no_path_stops_nothing(self):
        git(self.repos["r"], "remote", "remove", "origin")
        self.repos["gone"], self.repos["fine"] = self.root / "gone", self.clone("fine")
        self.cfg["repos"] = {name: {"path": str(path)} for name, path in self.repos.items()}
        self.push("Second")
        self.sync()
        self.assertTrue((self.repos["fine"] / "Second").exists())
        self.assertEqual({e["repo"] for e in self.logged("check_failed")}, {"r", "gone"})

    def test_with_the_key_off_it_fetches_and_moves_nothing(self):
        self.cfg["update_checkouts"] = False
        before = self.head()
        self.push("Second")
        self.sync()
        self.assertEqual(self.head(), before)
        self.assertIn("origin/main", run("git", "-C", str(self.repos["r"]), "branch", "-r", "--contains", run("git", "-C", str(self.origin), "rev-parse", "main").strip()))

    def test_only_true_or_false_is_a_setting(self):
        self.assertEqual([checkouts.bad_setting(cfg) for cfg in ({}, {"update_checkouts": True}, {"update_checkouts": False}, {"update_checkouts": "yes"}, {"update_checkouts": 1})], [False, False, False, True, True])

    def test_the_installed_clone_is_never_fetched_or_moved_also_through_a_symlink(self):
        link = self.root / "link"
        link.symlink_to(self.repos["r"])
        self.cfg["repos"] = {"link": {"path": str(link)}}
        self.push("Second")
        with mock.patch("workshop.updates.CHECKOUT", self.repos["r"].resolve()), mock.patch("workshop.checkouts.fetch") as fetched:
            self.sync()
        fetched.assert_not_called()
        self.assertEqual(self.logged("checkout_left"), [])

    def test_a_merge_the_tick_sees_first_marks_its_repo_due(self):
        run_ = mock.Mock(repo="r", key="1", merged_by="", worktree="", environments={})
        landing = mock.Mock(store=self.engine.store, clock=lambda: self.now, _ready_at=mock.Mock(return_value=None), _changed=mock.Mock(return_value=[]), _check_after_merge=mock.Mock(return_value=True))
        Landing._merged(landing, run_, {"state": "MERGED", "baseRefName": "main", "headRefOid": "h"})
        self.assertEqual(json.loads((self.engine.store.root / checkouts.MERGED).read_text()), {"r": self.now})


if __name__ == "__main__":
    unittest.main()
