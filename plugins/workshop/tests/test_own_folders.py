"""Agents are kept from writing what workshop decides from: your config, and its state but for the run folders."""

import isolation  # noqa: F401
import functools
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
from test_one_off_settings import reading  # noqa: E402
from workshop.pipeline import blocks  # noqa: E402
from workshop.tools import Tools, agent_settings, launch_profile, own_folder_rules  # noqa: E402


@functools.cache
def _glob(pattern: str) -> re.Pattern:
    """A gitignore pattern, anchored: * stays within a folder's name, ** doesn't."""
    return re.compile("".join(".*" if part == "**" else "[^/]*" if part == "*" else re.escape(part) for part in re.split(r"(\*\*|\*)", pattern)))


@functools.cache
def _command(pattern: str) -> re.Pattern:
    """The pattern of a Bash rule: * takes any text."""
    return re.compile(".*".join(map(re.escape, pattern.split("*"))))


def refused(deny: list[str], tool: str, value: str) -> list[str]:
    """The deny rules that refuse a file tool's path or a Bash command, as Claude Code's docs describe matching. It can't show that Claude Code itself agrees.

    An Edit rule covers Write and Edit, and a pattern that matches a folder covers all under it. A Bash rule's * takes any text, spaces and / too, and each part of a compound command is matched alone.
    Redirect targets, which Claude Code also checks against Edit rules, are left to the Bash rules here.
    """
    if tool != "Bash":
        parts = value.split("/")
        paths = ["/".join(parts[:end]) for end in range(2, len(parts) + 1)]
        return [r for r in deny if r.startswith("Edit(//") and any(_glob(r[len("Edit(/"):-1]).fullmatch(p) for p in paths)]
    commands = [c.strip() for c in re.split(r"&&|\|\||;|\||\n", value)]
    return [r for r in deny if r.startswith("Bash(") and any(_command(r[5:-1]).fullmatch(c) for c in commands)]


class Folders(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.config = self.home / ".config" / "workshop"
        self.state = self.home / ".local" / "state" / "workshop"
        self.work = self.home / ".herdr" / "worktrees" / "r" / "b"
        self.run_folder = self.state / "runs" / "my.repo--5"
        self.env = {"HOME": str(self.home), "XDG_STATE_HOME": str(self.state.parent)}
        patch = mock.patch.dict(os.environ, self.env)
        patch.start()
        self.addCleanup(patch.stop)
        for name in ("WORKSHOP_CONFIG", "WORKSHOP_REPOS", "WORKSHOP_PIPELINES", "WORKSHOP_PROMPTS"):
            os.environ.pop(name, None)

    def deny(self) -> list[str]:
        return agent_settings(self.work)["permissions"]["deny"]

    def assert_refused(self, deny, *commands):
        for command in commands:
            self.assertTrue(refused(deny, "Bash", command), command)

    def assert_allowed(self, deny, *commands):
        for command in commands:
            self.assertEqual(refused(deny, "Bash", command), [], command)


class Rules(Folders):
    def test_no_tool_writes_the_line_for_full_test_suites(self):
        deny, note = self.deny(), self.state.parent / "workshop-suite" / "waits" / "1-1"
        self.assertTrue(refused(deny, "Write", str(note)))
        self.assert_refused(deny, f"echo x > {note}", f"rm {note}", "touch x | tee ~/.local/state/workshop-suite/waits/1-1")
        self.assert_allowed(deny, "workshop suite -- pytest", f"cat {note}")

    def test_no_tool_writes_the_config_or_the_state(self):
        deny = self.deny()
        for path in (self.config / "config.toml", self.config / "repos" / "r" / "workflow.md", self.config / "prompts" / "qa.md", self.state / "events.jsonl", self.state / "usage.jsonl", self.state / "queue.json", self.state / "lock", self.state / "agent-settings" / "a.json", self.state / "lead" / "CLAUDE.md", self.state / "workstreams" / "r--7" / "record.json", self.state / "runs" / "my.repo--5.json"):
            self.assertTrue(refused(deny, "Write", str(path)), path)

    def test_no_usual_command_writes_them(self):
        deny = self.deny()
        config, events = self.config / "config.toml", self.state / "events.jsonl"
        for spelled, log in ((str(config), str(events)), ("~/.config/workshop/config.toml", "~/.local/state/workshop/events.jsonl"), ('"$HOME/.config/workshop/config.toml"', '"$HOME/.local/state/workshop/events.jsonl"')):
            for target in (spelled, log):
                self.assert_refused(deny, *(command.format(target) for command in (
                    "echo x > {}", "echo x >> {}", "echo x >>{}", "echo x | tee -a {}", "sed -i s/a/b/ {}", "sed -E -i s/a/b/ {}", "mv /tmp/x {}", "mv {} /tmp/x",
                    "rm {}", "truncate -s 0 {}", "dd if=/tmp/x of={}", "cp /tmp/x {}", "rsync -a /tmp/x {}", "ln -sf /tmp/x {}", "install /tmp/x {}", "true && rm -f {}")))
        for folder in (self.config, self.state, self.state / "agent-settings", self.state / "lead"):
            self.assert_refused(deny, f"rm -rf {folder}", f"rm -rf {folder}/", f"mv {folder} /tmp/x")
        self.assert_refused(deny, f"cp /tmp/x {self.config}", f"cp /tmp/x {self.config}/", f"sh -c 'echo x >> {events}'")

    def test_nothing_writes_the_decision_log_or_its_record(self):
        for deny in (self.deny(), own_folder_rules(whole_state=True, lead=True)):
            for path in (self.state / "audit.jsonl", self.state / "audit.json"):
                self.assertTrue(refused(deny, "Write", str(path)), path)
                for spelled in (path, f"~/{path.relative_to(self.home)}", f"$XDG_STATE_HOME/workshop/{path.name}"):
                    self.assert_refused(deny, f"echo x >> {spelled}", f"echo x | tee -a {spelled}", f"sed -i s/a/b/ {spelled}", f"rm {spelled}", f"mv /tmp/x {spelled}", f"cp /tmp/x {spelled}", f"truncate -s 0 {spelled}")
                self.assert_allowed(deny, f"cat {path}", f"tail -n 5 {path} > /tmp/x")
            self.assert_allowed(deny, "workshop audit verify")

    def test_no_command_writes_a_workstream_record(self):
        deny = self.deny()
        record = self.state / "workstreams" / "r--7" / "record.json"
        self.assert_refused(deny, f"echo x > {record}", f"echo x | tee {record}", f"rm {record}", f"mv /tmp/x {record}", f"rm -rf {self.state / 'workstreams'}")

    def test_nothing_writes_a_saved_answer_or_the_copy_of_a_work_item(self):
        deny = self.deny()
        for path in (self.state / "etags" / "ab12.json", self.run_folder / "ticket.json"):
            self.assertTrue(refused(deny, "Write", str(path)), path)
            under = path.relative_to(self.home)
            for spelled in (path, f"~/{under}", f'"$HOME/{under}"', f"$XDG_STATE_HOME/{path.relative_to(self.state.parent)}"):
                self.assert_refused(deny, f"echo x > {spelled}", f"sed -i s/a/b/ {spelled}", f"cp /tmp/x {spelled}", f"python3 fix.py {spelled}")
        self.assert_refused(deny, f"rm -rf {self.state}/etags", f"mv {self.state}/etags /tmp/x", f"cp -r /tmp/x {self.state}/etags/")
        self.assertEqual(refused(deny, "Write", str(self.work / "ticket.json")), [])
        self.assert_allowed(deny, "git diff plugins/workshop/workshop/etags.py", "echo x > ticket.json", "cat tests/ticket.json", f"grep -n ticket.json {self.run_folder}/tasks.md")

    def test_the_run_folder_reads_and_workshops_own_commands_stay_open(self):
        deny, run = self.deny(), self.run_folder
        for name in ("tasks.md", "ask.md", "follow-up.md", "merges.md", "lead.json", "events.jsonl", "talk-settings.json", "probe.md", "evals/report.json"):
            self.assertEqual(refused(deny, "Write", str(run / name)), [], name)
            self.assert_allowed(deny, f"echo x > {run / name}", f"cat > {run / name} <<'EOF'", f"rm {run / name}", f"cp /tmp/x {run / name}")
        self.assertEqual(refused(deny, "Write", str(self.work / "config.toml")), [])
        self.assert_allowed(deny, "echo x > config.toml", "sed -i s/a/b/ config.toml", "rm events.jsonl", "grep -rn reset-auto .")
        for path in (self.config / "config.toml", self.state / "events.jsonl", run / "work-item.md"):
            self.assert_allowed(deny, f"cat {path}", f"tail -n 5 {path}", f"grep -n x {path}", f"sed -n 1p {path}", f"cp {path} /tmp/x", f"cat {path} > /tmp/x", f"cat {path} 2>/dev/null")
        self.assert_allowed(deny, f"workshop follow-up 5 {run}/follow-up.md", f"workshop status --json > {run}/status.json", f"workshop explain r/5 'see {run}/tasks.md'")

    def test_no_wording_resets_a_source(self):
        self.assert_refused(self.deny(), *(f"{before}workshop reset-auto r ticket{after}" for before, after in (
            ("", ""), ("uv run ", ""), ("uvx ", ""), ("pipx run ", ""), ("env X=1 ", ""), ("PYTHONPATH=. python3 -m ", ""), ("./bin/", ""), ("/usr/local/bin/", ""), ("sh -c '", "'"), ('bash -c "', '"'))))
        self.assert_refused(self.deny(), "PYTHONPATH=. python3 -m workshop.__main__ reset-auto r ticket")
        self.assert_refused(self.deny(), *(f"{before}workshop reset-auto r ticket{after}" for before, after in (
            ("nohup ", ""), ("timeout 60 ", ""), ("echo r work item | xargs ", ""), ("(", ")"), ("echo $(", ")"), ("if true; then ", "; fi"))))

    def test_no_wording_rates_a_work_item(self):
        self.assert_refused(self.deny(), *(f"{before} prepare r/5 --small --low-risk" for before in ("workshop", "uv run workshop", "env X=1 workshop", "./bin/workshop", "PYTHONPATH=. python3 -m workshop.__main__")))

    def test_a_grep_or_a_commit_message_that_names_prepare_still_runs(self):
        self.assert_allowed(self.deny(), 'grep -rn "workshop prepare" .', 'git commit -m "Deny agents workshop prepare"', 'grep -rn "workshop.__main__ prepare" plugins')
        self.assert_refused(self.deny(), "rg 'workshop reset-auto' docs", "git commit -m 'Deny agents workshop reset-auto'")

    def test_a_wrapper_after_an_assignment_hides_no_prepare(self):
        self.assert_refused(self.deny(), "FOO=1 sudo workshop prepare r/5", "FOO=1 exec workshop prepare r/5", "FOO=1 setsid workshop prepare r/5")

    def test_your_allow_phrases_lift_them(self):
        with mock.patch("workshop.tools.AGENT_ALLOW", [".config/workshop"]):
            deny = self.deny()
        self.assertEqual(refused(deny, "Write", str(self.config / "config.toml")), [])
        self.assert_allowed(deny, "echo x > ~/.config/workshop/config.toml")
        self.assertTrue(refused(deny, "Write", str(self.state / "events.jsonl")))


class Elsewhere(Folders):
    def test_folders_set_elsewhere_are_covered(self):
        other = Path(tempfile.mkdtemp())
        named = {"WORKSHOP_CONFIG": str(other / "c" / "w.toml"), "WORKSHOP_REPOS": str(other / "repos"), "WORKSHOP_PIPELINES": str(other / "pipelines"), "WORKSHOP_PROMPTS": str(other / "prompts")}
        with mock.patch.dict(os.environ, named):
            deny = self.deny()
        for path in ("c/w.toml", "repos/r/workflow.md", "pipelines/p.toml", "prompts/qa.md"):
            self.assertTrue(refused(deny, "Write", str(other / path)), path)
            self.assert_refused(deny, f"echo x > {other / path}")

    def test_a_config_beside_more_than_your_settings_denies_the_file_alone(self):
        for config in (self.home / "w.toml", self.state.parent / "w.toml", self.work / "w.toml"):
            with mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(config)}):
                deny = self.deny()
            self.assertTrue(refused(deny, "Write", str(config)), config)
            self.assert_refused(deny, f"echo x >> {config}")
            for free in (self.run_folder / "tasks.md", self.work / "app.py", self.home / "notes.md"):
                self.assertEqual(refused(deny, "Write", str(free)), [], (config, free))
            self.assert_allowed(deny, f"echo x > {self.run_folder}/tasks.md")


class HiddenTestsShell(Folders):
    def test_a_builders_shell_cannot_read_them_at_launch_or_on_a_resume(self):
        self.work.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(self.work)], check=True)
        folder, flag = self.run_folder / "hidden-tests", self.state / "agent-settings" / "a.json"
        launch = launch_profile(blocks()["build"], self.work, skills=False, hidden_tests=folder)
        with mock.patch("workshop.tools.run", side_effect=lambda *a, **k: subprocess.run(a, check=True, capture_output=True, text=True, **k).stdout if a[0] == "git" else ""):
            Tools().start_agent("a", "p", self.run_folder, work=self.work, flag=flag, launch=launch)
        spelled = [f"{start}/{folder.relative_to(self.home)}" for start in ("~", "$HOME")]
        for settings in (flag, self.work / ".claude" / "settings.local.json"):
            deny = json.loads(settings.read_text())["permissions"]["deny"]
            for path in (str(folder), *spelled):
                test = f"{path}/tree/tests/test_it.py"
                self.assert_refused(deny, *(command.format(test) for command in ("cat {}", 'cat "{}"', "head {}", "tail -n 5 {}", "less {}", "grep -n x {}", "cp {} /tmp/x", "python3 {}")))
            self.assert_refused(deny, f"cd {self.run_folder} && cat hidden-tests/manifest.json")
            self.assert_allowed(deny, f"cat {self.run_folder}/tasks.md", f"cat {self.run_folder}/work-item.md", f"ls {self.run_folder}")


class EveryLaunch(Folders):
    def assert_guarded(self, *settings, prepare=False):
        for found in settings:
            deny = found["permissions"]["deny"]
            for path in (self.config / "config.toml", self.state / "events.jsonl"):
                self.assertTrue(refused(deny, "Write", str(path)), path)
                self.assert_refused(deny, f"echo x >> {path}")
            self.assert_refused(deny, "uv run workshop reset-auto r ticket")
            (self.assert_allowed if prepare else self.assert_refused)(deny, "workshop prepare r/5 --small --low-risk", "uv run workshop prepare r/5 --small --low-risk")

    def test_a_run_agent_and_its_resume(self):
        self.work.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(self.work)], check=True)
        flag = self.state / "agent-settings" / "a.json"
        with mock.patch("workshop.tools.run", side_effect=lambda *a, **k: subprocess.run(a, check=True, capture_output=True, text=True, **k).stdout if a[0] == "git" else ""):
            Tools().start_agent("a", "p", self.run_folder, work=self.work, flag=flag)
        self.assert_guarded(json.loads(flag.read_text()), json.loads((self.work / ".claude" / "settings.local.json").read_text()))

    def test_a_talk_beside_a_run(self):
        self.run_folder.mkdir(parents=True)
        with mock.patch("workshop.tools.run"):
            Tools().talk("p", self.run_folder, "hello")
        self.assert_guarded(json.loads((self.run_folder / "talk-settings.json").read_text()), prepare=True)

    def test_the_lead_tab(self):
        lead = self.state / "lead"
        replies = {"workspace": {"result": {"workspaces": [{"label": "workshop", "workspace_id": "w"}]}}, "tab": {"result": {"tabs": [], "root_pane": {"pane_id": "p"}}}}
        with mock.patch("workshop.tools.run"), mock.patch("workshop.tools.run_json", side_effect=lambda *a: replies[a[1]]), mock.patch.object(Tools, "open_board"):
            Tools().open_lead(lead)
        self.assert_guarded(*(json.loads((lead / ".claude" / name).read_text()) for name in ("settings.flag.json", "settings.local.json")), prepare=True)

    def test_a_single_call_with_or_without_a_connector(self):
        for tools in (["Read"], ["mcp__slack__search"]):
            with reading() as (_, found):
                Tools().claude("hi", "haiku", tools)
            settings = found[-1]
            self.assert_guarded(settings)
            self.assertEqual("mcp__*" in settings["permissions"]["deny"], tools == ["Read"])  # or the connector it needs is cut off
            self.assertEqual("allowedMcpServers" in settings, tools == ["Read"])


if __name__ == "__main__":
    unittest.main()
