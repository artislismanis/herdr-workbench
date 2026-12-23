"""No agent and no Lead tab pushes straight to a base branch. docs/reference/safety.md"""

import isolation  # noqa: F401
import json
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_own_folders import refused  # noqa: E402
from workshop import tools  # noqa: E402
from workshop.tools import agent_settings, keep_on_resume  # noqa: E402

FORMS = ("main", "HEAD:main", "feature:main", "+main", "+HEAD:main", "refs/heads/main", "HEAD:refs/heads/main")
STILL_RUN = ("feature", "-u origin workshop/964", "fix-main", "main-fix", "feature/main", "main:feature")
STARTS = ("git ", "git -C /w ", "git -c a=b ", "/usr/bin/git ")
SHELLS = ("sh -c", "bash -c", "bash -lc", "zsh -c")


def commands(ref: str) -> list[str]:
    pushes = [f"push origin {said}{after}" for said in (ref, f'"{ref}"', f"'{ref}'") for after in ("", " --porcelain", " other", " 2>&1", ">log", "<in", "&")]
    return [*(f"{start}{push}" for start in STARTS for push in pushes), *(f'{shell} "git push origin {ref}{after}"' for shell in SHELLS for after in ("", " -v", ">log"))]


class BasePushes(unittest.TestCase):
    def check(self, deny: list[str], base: str = "main") -> None:
        for form in FORMS:
            for command in commands(form.replace("main", base)):
                self.assertTrue(refused(deny, "Bash", command), command)
        for push in STILL_RUN:
            for command in (f"git push origin {push}", f'sh -c "git push origin {push}"', f"git -C /w push origin {push}"):
                self.assertEqual(refused(deny, "Bash", command.replace("main", base)), [], command)

    def test_a_run_agent_fresh_or_resumed_is_refused(self):
        self.check(agent_settings(Path("/w"), base="main")["permissions"]["deny"])
        work = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q", str(work)], check=True)
        self.check(json.loads(keep_on_resume(work, "", "", base="main"))["permissions"]["deny"])

    def test_a_stacked_run_is_refused_the_base_of_its_repo_too(self):
        with mock.patch.object(tools, "BASES", ["main"]):
            deny = agent_settings(Path("/w"), base="below")["permissions"]["deny"]
        self.check(deny)
        self.check(deny, "below")

    def test_a_talk_is_refused(self):
        with tempfile.TemporaryDirectory() as files, mock.patch("workshop.tools.run") as called, mock.patch.object(tools, "BASES", ["main"]):
            tools.Tools().talk("p1", Path(files), "hello")
            argv = shlex.split(called.call_args.args[-1])
            self.check(json.loads(Path(argv[argv.index("--settings") + 1]).read_text())["permissions"]["deny"])

    def test_the_lead_tab_is_refused_every_base_and_allow_lifts_it(self):
        made = {"result": {"root_pane": {"pane_id": "p1"}}}
        for allow, held in (([], True), (["push *:trunk"], False)):
            with tempfile.TemporaryDirectory() as home, mock.patch("workshop.tools.run"), mock.patch("workshop.tools.run_json", return_value=made), mock.patch.object(tools, "BASES", ["main", "trunk"]):
                tools.Tools()._lead_tab("w", Path(home) / "lead", "brief", [], allow, "Lead", "Lead", resume=True)
                deny = json.loads((Path(home) / "lead" / ".claude" / "settings.flag.json").read_text())["permissions"]["deny"]
            self.check(deny)
            self.assertEqual(bool(refused(deny, "Bash", "git push origin HEAD:trunk")), held)

    def test_a_message_that_mentions_the_base_still_commits(self):
        deny = agent_settings(Path("/w"), base="main")["permissions"]["deny"]
        self.assertEqual(refused(deny, "Bash", 'git -C /w commit -m "Refuse a push to main"'), [])

    def test_a_single_call_leaves_them_out_as_its_settings_go_on_the_command_line(self):
        done = subprocess.CompletedProcess([], 0, json.dumps({"result": "ok", "usage": {}}), "")
        with mock.patch("workshop.tools.subprocess.run", return_value=done) as called, mock.patch.object(tools, "BASES", ["main"]):
            tools.Tools().claude("hi", "haiku", [])
        argv = called.call_args.args[0]
        self.assertEqual(refused(json.loads(argv[argv.index("--settings") + 1])["permissions"]["deny"], "Bash", "git push origin main"), [])


class Bases(unittest.TestCase):
    def test_every_command_learns_the_base_of_each_repo(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(tools, "BASES", []):
            config = Path(folder, "config.toml")
            config.write_text(f'[repos.a]\npath = "{folder}"\nbase = "trunk"\n[repos.b]\npath = "{folder}"\n', encoding="utf-8")
            with mock.patch.dict("os.environ", {"WORKSHOP_CONFIG": str(config), "XDG_STATE_HOME": folder}):
                from workshop import __main__ as cli

                cli.main(["list"])
            self.assertEqual(sorted(tools.BASES), ["main", "trunk"])


if __name__ == "__main__":
    unittest.main()
