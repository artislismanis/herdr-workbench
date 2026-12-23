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

from workshop import tools  # noqa: E402
from workshop.pipeline import blocks, state_root  # noqa: E402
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

    def started(self, step, files, work, before=None, own=None):
        """The settings an agent starts with, and those it resumes with."""
        flag = Path(tempfile.mkdtemp()) / "agent-settings" / "a.json"
        launch = launch_profile(blocks()[step], work, skills=False)
        with mock.patch("workshop.tools.run") as called:
            called.side_effect = lambda *a, **k: str(work / ".git") if a[0] == "git" else ""
            Tools().start_agent("a", "p1", files, work=work, launch=launch, before=before, flag=flag, **({"own": own} if own else {}))  # the base has no `own`
        return json.loads(flag.read_text()), json.loads((work / ".claude" / "settings.local.json").read_text())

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
        self.assertLess(len(argv[argv.index("--settings") + 1].encode()), 120 * 1024)  # one argument holds 128 KiB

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

    def test_the_checker_is_refused_each_write_to_github_behind_a_shell_or_env(self):
        flag, local = self.started("second-check", self.check, self.repo(self.check / "checkout"), own=tools.RunFolder(self.check, checker=True))
        acts = (
            "gh pr merge 5", "gh pr comment 5 -b hi", "gh pr create --fill", "gh api -X POST repos/o/r/issues", "gh api repos/o/r/issues -f title=x", "git push", "git push origin HEAD",
            "gh -R o/r pr merge 5", "gh pr -R o/r merge 5", "gh gist create a.txt",
        )
        wraps = ("bash -c '{}'", 'sh -c "{}"', "env {}", "env GH_HOST=x {}")
        for settings in (flag, local):
            for wrap in wraps:
                for act in acts:
                    self.assertTrue(refused(settings, wrap.format(act)), wrap.format(act))
                for read in ("gh pr view 5", "gh pr view 5 --json mergeable,reviews,comments", "gh pr diff 5"):
                    self.assertFalse(refused(settings, wrap.format(read)), wrap.format(read))


if __name__ == "__main__":
    unittest.main()
