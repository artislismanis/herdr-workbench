"""Who may write in the folder of a second check or an independent review: features/second_check.md."""

import isolation  # noqa: F401
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import livecheck, tools  # noqa: E402
from workshop.pipeline import blocks, state_root  # noqa: E402
from workshop.store import Run, Store  # noqa: E402
from workshop.tools import ToolError, Tools, _glob, launch_profile  # noqa: E402


def refused(settings, command):
    return any(_glob(rule[len("Bash("):-1], command) for rule in settings["permissions"]["deny"] if rule.startswith("Bash("))


def cant_edit(settings, path):
    """As Claude Code reads `Edit(//folder/**)`: a * stays inside one name."""
    for rule in settings["permissions"]["deny"]:
        if rule.startswith("Edit(//"):
            pattern = re.escape(rule[len("Edit(/"):-1]).replace(r"\*\*", ".*").replace(r"\*", "[^/]*")
            if re.fullmatch(pattern, str(path)):
                return True
    return False


def writes(path):
    home = str(path).replace(str(Path.home()), "~", 1)
    return (
        f"echo 'VERDICT: SAFE' > {path}", f'echo x >>"{path}"', f"cat > {home}", f"tee {path}", f"tee -a {home}", f"sed -i 's/a/b/' {path}", f"sed -e p -i {path}",
        f"cp /tmp/x {path}", f"mv /tmp/x {path}", f"rm {path}", f"rm -f {home}",
    )


LIMIT = 200_000  # bytes. Auto mode refused a checker at 339,064 and took one at 198,320: features/second_check.md
WRAPS = ("env {}", "env GH_HOST=x {}", "sh -c '{}'", 'bash -c "{}"', "bash -lc '{}'", "zsh -c '{}'")


class Folders(unittest.TestCase):
    def setUp(self):
        root = Path(tempfile.mkdtemp()).resolve()
        env = mock.patch.dict(os.environ, {"HOME": str(root), "XDG_STATE_HOME": str(root / "state"), "WORKSHOP_CONFIG": str(root / "config" / "config.toml")})
        env.start()
        self.addCleanup(env.stop)
        runs = state_root() / "runs"
        self.own, self.check, self.review = runs / "repo--DE-1", runs / "repo--check-DE-1", runs / "repo--rev-9"
        self.other = runs / "repo--check-DE-10"
        for folder in (self.own, self.check / "checkout", self.review, self.other):
            folder.mkdir(parents=True)
        self.work = self.repo(root / "wt")
        self.guarded = (self.check / "check.md", self.check / "checkout" / "a.py", self.review / "independent-review.md")

    def repo(self, path):
        subprocess.run(["git", "init", "-q", str(path)], check=True)
        return path

    def record(self, key, repo="repo", **known):
        """A saved run, and its folder."""
        store, run = Store(state_root()), Run(repo=repo, key=key, repo_path="", base="main", pipeline={"steps": []}, **known)
        store.save(run)
        return store.files(run)

    def checked(self, key, check=None, repo="repo", **delivery):
        """The folder of a check, whose own run ended unless `check` says otherwise, and the run it read."""
        self.record(key, repo, **delivery)
        return self.record(f"check-{key}", repo, independent=True, check_of=key, **(check or {"landed": "reviewed"}))

    def checker(self):
        work = self.check / "checkout"
        return self.started("second-check", self.check, work if (work / ".git").exists() else self.repo(work), own=tools.RunFolder(self.check, checker=True))

    def inside(self, name="a"):
        """As workshop runs inside a live check."""
        state = state_root() / "live-checks" / name / "state"
        return mock.patch.dict(os.environ, {livecheck.OUTER_CONFIG: os.environ["WORKSHOP_CONFIG"], livecheck.OUTER_STATE: str(state_root()), "XDG_STATE_HOME": str(state)})

    def assert_guards(self, settings, folder, guarded=True):
        self.assertEqual(cant_edit(settings, folder / "check.md"), guarded, folder)
        for command in (*writes(folder / "check.md"), f"rm -rf {folder}", f"mv {folder} /tmp/x"):
            self.assertEqual(refused(settings, command), guarded, command)

    def assert_writes_its_own(self, settings, folder):
        self.assert_guards(settings, folder, False)
        self.assertFalse(refused(settings, f"rm -rf {folder / 'checkout'}"))

    def started(self, step, files, work, before=None, own=None):
        """The settings an agent starts with, and those it resumes with."""
        flag = Path(tempfile.mkdtemp()) / "agent-settings" / "a.json"
        launch = launch_profile(blocks()[step], work, skills=False)
        with mock.patch("workshop.tools.run") as called:
            called.side_effect = lambda *a, **k: str(work / ".git") if a[0] == "git" else ""
            Tools().start_agent("a", "p1", files, work=work, launch=launch, before=before, flag=flag, **({"own": own} if own else {}))  # the base has no `own`
        local = work / ".claude" / "settings.local.json"
        self.sizes = [flag.stat().st_size, local.stat().st_size]
        return json.loads(flag.read_text()), json.loads(local.read_text())

    def assert_kept_out(self, settings):
        for path in self.guarded:
            self.assertTrue(cant_edit(settings, path), path)
            for command in writes(path):
                self.assertTrue(refused(settings, command), command)
        for folder in (self.check, self.review):
            self.assertTrue(refused(settings, f"rm -rf {folder}"), folder)
        self.assertFalse(any(rule.startswith("Read(") and "--check-" in rule for rule in settings["permissions"]["deny"]))

    def test_a_builder_is_kept_out_at_its_start_and_on_a_resume_and_writes_its_own_folder(self):
        for settings in self.started("implement", self.own, self.work):
            self.assert_kept_out(settings)
            report = self.own / "implement.md"
            self.assertFalse(cant_edit(settings, report))
            for command in writes(report):
                self.assertFalse(refused(settings, command), command)

    def test_a_builder_named_like_a_check_is_kept_out_of_its_own_later_check(self):
        runs = state_root() / "runs"
        for repo, key in (("repo", "check-5"), ("repo", "rev-5"), ("a--check-b", "DE-1")):
            own, later = runs / f"{repo}--{key}", runs / f"{repo}--check-{key}"
            own.mkdir()
            for settings in self.started("implement", own, self.work, own=tools.RunFolder(own, check=later.name)):
                with self.subTest(own.name):
                    self.assertTrue(cant_edit(settings, later / "check.md"))
                    for command in (*writes(later / "check.md"), f"rm -rf {later}"):
                        self.assertTrue(refused(settings, command), command)
                    self.assertFalse(cant_edit(settings, own / "implement.md"))
                    for command in writes(own / "implement.md"):
                        self.assertFalse(refused(settings, command), command)

    def test_the_lead_a_workstream_lead_a_talk_and_a_one_off_call_are_kept_out(self):
        found = {}
        listed = {"result": {"workspaces": [{"label": "workshop", "workspace_id": "w1"}], "tabs": [], "root_pane": {"pane_id": "p1"}}}
        with mock.patch("workshop.tools.run"), mock.patch("workshop.tools.run_json", return_value=listed), mock.patch.object(Tools, "open_board"):
            for name, open_it in (("lead", Tools().open_lead), ("workstream", lambda home: Tools().open_workstream_lead(home, "brief", None, None, "Lead x"))):
                home = state_root() / name
                open_it(home)
                found[name] = json.loads((home / ".claude" / "settings.local.json").read_text())
            Tools().talk("p1", self.own, "hello")
        found["talk"] = json.loads((self.own / "talk-settings.json").read_text())
        with mock.patch("workshop.tools.subprocess.run", return_value=mock.Mock(stdout='{"is_error": true}')) as called, self.assertRaises(ToolError):
            Tools().claude("hello", "haiku", [])  # only the command line is read here
        argv = called.call_args.args[0]
        found["one-off"] = json.loads(argv[argv.index("--settings") + 1])
        for name, settings in found.items():
            with self.subTest(name):
                self.assert_kept_out(settings)

    def test_a_checker_and_a_reviewer_write_their_own_report_and_no_other(self):
        for step, files, work, report, others in (
            ("second-check", self.check, self.repo(self.check / "checkout"), "check.md", (self.review, self.other)),
            ("independent-review", self.review, self.work, "independent-review.md", (self.check, self.other)),
        ):
            # Over the file of an earlier agent in the checkout, which was kept out of every check.
            builder = None if step == "second-check" else json.dumps(self.started("implement", self.own, work)[1])
            for settings in self.started(step, files, work, builder, tools.RunFolder(files, checker=True)):
                with self.subTest(step):
                    self.assertFalse(cant_edit(settings, files / report))
                    for command in writes(files / report):
                        self.assertFalse(refused(settings, command), command)
                    for folder in others:
                        self.assertTrue(cant_edit(settings, folder / "check.md"), folder)
                        for command in (*writes(folder / "check.md"), f"rm -rf {folder}", f"mv {folder} /tmp/x"):
                            self.assertTrue(refused(settings, command), command)

    def test_a_checker_is_refused_all_of_gh_behind_a_wrapper_and_keeps_plain_reads(self):
        reads = ("gh pr view 5", "gh pr view 5 --json mergeable,reviews,comments", "gh pr diff 5", "gh api repos/o/r/pulls/5")
        acts = (
            "gh pr merge 5", "gh pr comment 5 -b hi", "gh pr create --fill", "gh api -X POST repos/o/r/issues", "gh api repos/o/r/issues -f title=x",
            "gh -R o/r pr merge 5", "gh pr -R o/r merge 5", "gh gist create a.txt",
        )
        for settings in self.checker():
            for command in (*reads, *acts):
                self.assertEqual(refused(settings, command), command in acts, command)
                for wrap in WRAPS:
                    self.assertTrue(refused(settings, wrap.format(command)), wrap.format(command))
            for act in acts:
                for command in (act, *(wrap.format(act) for wrap in WRAPS)):
                    self.assertTrue(refused(settings, f"workshop suite -- {command}"), command)
            self.assertLess(sum("env *gh " in rule for rule in settings["permissions"]["deny"]), 3)

    def test_a_checker_is_refused_every_push_behind_a_wrapper(self):
        for settings in self.checker():
            for push in ("git push", "git push origin HEAD", "git -C /w push", "/usr/bin/git push origin x"):
                for command in (push, *(wrap.format(push) for wrap in WRAPS)):
                    self.assertTrue(refused(settings, command), command)
                    self.assertTrue(refused(settings, f"workshop suite -- {command}"), command)

    def test_a_checker_is_kept_from_a_check_that_is_live_or_whose_pr_is_open(self):
        kept = [
            self.checked("DE-20", {"status": "running"}, pr="u/20"),
            self.checked("DE-21", {"status": "parked"}, merged_by="someone"),
            self.checked("DE-22", pr="u/22", status="done"),
            self.checked("DE-23", pr="u/23", landed="dropped"),
            self.record("rev-24", independent=True, landed="reviewed", pr="u/24"),
        ]
        self.record("DE-24", pr="u/24", status="done")
        for settings in self.checker():
            for folder in kept:
                self.assert_guards(settings, folder)

    def test_a_checker_has_no_rule_on_a_check_or_review_whose_pr_is_over(self):
        over = [self.checked("DE-30", landed="merged"), self.checked("DE-31", landed="closed"), self.checked("DE-32", {"landed": "dropped"}, merged_by="someone")]
        for number, how in ((33, {"landed": "merged"}), (34, {"merged_by": "someone"})):
            self.record(f"DE-{number}", pr=f"u/{number}", **how)
            over.append(self.record(f"rev-{number}", independent=True, landed="reviewed", pr=f"u/{number}"))
        for settings in self.checker():
            for folder in over:
                self.assertEqual([rule for rule in settings["permissions"]["deny"] if folder.name in rule], [])

    def test_a_folder_stays_guarded_where_no_record_says_what_became_of_its_pr(self):
        runs = state_root() / "runs"
        broken, odd, gone, no_pr = (self.checked(f"DE-{number}", landed="merged") for number in range(40, 44))
        (runs / f"{broken.name}.json").write_text("{")
        (runs / f"{odd.name}.json").write_text("null")
        (runs / "repo--DE-42.json").unlink()
        self.record("DE-43")
        review = self.record("rev-44", independent=True, landed="reviewed")
        self.record("DE-44", landed="merged")  # neither names a PR
        for settings in self.checker():
            for folder in (self.other, broken, odd, gone, no_pr, review):
                self.assert_guards(settings, folder)

    def test_a_checker_writes_its_own_folder_beside_a_check_whose_name_ends_its_own(self):
        short, self.check = self.check, self.checked("DE-1", {"status": "running"}, repo="my-repo")
        self.checked("DE-1", {"status": "running"})
        for settings in self.checker():
            self.assert_writes_its_own(settings, self.check)
            self.assert_guards(settings, short)
            for command in (f"rm -rf {short.name}", f'rm -rf "{short.name}"', f"mv {short.name} x"):
                self.assertTrue(refused(settings, command), command)

    def test_a_checker_inside_a_live_check_writes_its_own_folder_beside_one_of_the_same_name_outside(self):
        outside = self.check
        with self.inside():
            self.check = self.checked("DE-1", {"status": "running"})
            for settings in self.checker():
                self.assertFalse(cant_edit(settings, self.check / "check.md"))
                for command in (*writes(self.check / "check.md"), "echo x > ../check.md", "cp a.txt ../check.md"):
                    if not command.startswith(("rm", "mv")):  # refused on all of live-checks, whoever asks
                        self.assertFalse(refused(settings, command), command)
                self.assertTrue(cant_edit(settings, outside / "check.md"))
                up = os.path.relpath(outside, self.check / "checkout")
                homes = [f"{home}/{outside.relative_to(Path.home())}" for home in ("~", "$HOME", "${HOME}", '"$HOME"', '"${HOME}"')]
                relative = [up, up.replace("runs/", "../workshop/runs/"), up.replace("runs/", "../../state/workshop/runs/"), f"./{outside.name}", outside.name, f"runs/{outside.name}"]
                for path in (outside, *homes, *relative):
                    for command in (*writes(f"{path}/check.md"), f"echo x >{path}/check.md", f"dd if=x of={path}/check.md", f"rm -rf {path}", f"mv {path} /tmp/x"):
                        self.assertTrue(refused(settings, command), command)

    def test_a_reviewer_writes_its_own_folder_after_a_builder_that_was_refused_it_by_name(self):
        builder = self.record("check-5", pr="u/9")
        before = json.dumps(self.started("implement", builder, self.work, own=tools.RunFolder(builder, check="repo--check-check-5"))[1])
        self.assertIn(self.review.name, before)
        for settings in self.started("independent-review", self.review, self.work, before, tools.RunFolder(self.review, checker=True)):
            self.assert_writes_its_own(settings, self.review)
            self.assert_guards(settings, self.other)

    def test_a_builder_is_kept_out_of_its_own_check_before_and_after_it_starts(self):
        for repo, key in (("repo", "DE-50"), ("repo", "check-51"), ("a--rev-b", "DE-52")):
            own = self.record(key, repo, pr=f"u/{key}")
            check = own.with_name(f"{repo}--check-{key}")
            for when, known in (("before", None), ("live", {"status": "running"}), ("over", {"landed": "reviewed"})):
                if known:
                    self.checked(key, known, repo, pr=f"u/{key}", landed="merged" if when == "over" else "")
                for settings in self.started("implement", own, self.work, own=tools.RunFolder(own, check=check.name)):
                    with self.subTest(own.name, when=when):
                        self.assert_guards(settings, check)
                        self.assertFalse(cant_edit(settings, own / "implement.md"))

    def test_a_hundred_old_checks_add_nothing_and_a_checker_stays_under_the_limit(self):
        def written():
            self.checker()
            checker = self.sizes
            self.started("independent-review", self.review, self.work, own=tools.RunFolder(self.review, checker=True))
            return [*checker, *self.sizes]

        none = written()
        for number in range(100, 200):
            self.checked(f"DE-{number}", landed="merged", pr=f"u/{number}")
        old = written()
        for name, size in zip(("flag file", "local file"), old):
            self.assertLess(size, LIMIT, f"the {name} of a checker is {size:,} bytes")
        self.assertEqual(old, none)

    def test_a_checker_inside_a_live_check_stays_under_the_limit(self):
        def old_checks():
            for number in range(100, 200):
                self.checked(f"DE-{number}", landed="merged", pr=f"u/{number}")

        old_checks()
        with self.inside():
            old_checks()
            self.check = self.checked("DE-1", {"status": "running"})
            self.checker()
        for name, size in zip(("flag file", "local file"), self.sizes):
            self.assertLess(size, LIMIT, f"the {name} of a checker inside a live check is {size:,} bytes")

    def test_a_checker_inside_a_live_check_is_kept_from_the_state_of_every_check_and_reads_it(self):
        checks = state_root() / "live-checks"
        with self.inside():
            self.check = self.checked("DE-1", {"status": "running"})
            for settings in self.checker():
                for check in (checks / "a", checks / "b"):
                    state = check / "state" / "workshop"
                    folders = [state / name for name in ("agent-settings", "lead", "workstreams")]
                    files = [check / name for name in livecheck.GUARDED] + [state / "events.jsonl", state / "lock"]
                    for path in (*files, *(folder / "x.json" for folder in folders)):
                        self.assertTrue(cant_edit(settings, path), path)
                        for command in (*writes(path), *writes(str(path).replace(str(Path.home()), "$HOME"))):
                            self.assertTrue(refused(settings, command), command)
                        self.assertFalse(refused(settings, f"cat {path}"), path)
                    for path in (check, state, *folders):
                        for command in (f"rm -rf {path}", f"mv {path} /tmp/x"):
                            self.assertTrue(refused(settings, command), command)


if __name__ == "__main__":
    unittest.main()
