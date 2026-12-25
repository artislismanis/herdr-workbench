"""A deny rule holds with two spaces, a tab or a joined line between the words of a command: docs/reference/safety.md, "Spaces between words"."""

import isolation  # noqa: F401
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_kills import NAMED, SINGLE  # noqa: E402
from test_one_off_settings import OK, settings_file  # noqa: E402
from test_read_token import repo, started  # noqa: E402
from test_workstream_lead_commands import MADE, SPACES  # noqa: E402
from workshop import livecheck, spacing, tools  # noqa: E402
from workshop.__main__ import main  # noqa: E402
from workshop.pipeline import config_path, state_root  # noqa: E402
from workshop.tools import LOCAL_SETTINGS, RunFolder, Tools, agent_settings, launch_profile  # noqa: E402
from workshop.transcripts import DENIALS, GUARD_HOOK  # noqa: E402

LEAD_FLAG = ".claude/settings.flag.json"
PLUGIN = Path(__file__).resolve().parents[1]
GAPS = {"two spaces": "  ", "a tab": "\t", "a joined line": " \\\n"}


def spaced(command: str) -> list[str]:
    return [command.replace(" ", gap) for gap in GAPS.values()]


def call(command) -> str:
    return json.dumps({"session_id": "s-1", "tool_name": "Bash", "cwd": "/", "tool_input": {"command": command}})


def guard(flag: Path, stdin: str) -> tuple[int, str]:
    """What the hook of a session with these settings exits with and says."""
    with mock.patch("sys.stdin", io.StringIO(stdin)), mock.patch("sys.stderr", io.StringIO()) as said:
        return main(["acting-guard", str(flag)]), said.getvalue()


def lead(workstream: bool, work_items: str = "") -> Path:
    """The folder of a lead that has started, with both its settings files."""
    home = Path(tempfile.mkdtemp()) / "lead"
    with mock.patch.object(Tools, "open_board"), mock.patch("workshop.tools.run_json", side_effect=[SPACES, *([] if workstream else [{"result": {"tabs": []}}]), MADE]), mock.patch("workshop.tools.run"):
        Tools().open_workstream_lead(home, "Brief.", [], [], "Lead x") if workstream else Tools().open_lead(home, work_items=work_items)
    return home


def checker(inside: bool) -> dict:
    """The settings of a second check, beside the folders of other checks. `inside` is a run of a live check, which also keeps out of the state outside it."""
    outer = Path(tempfile.mkdtemp())
    with mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(outer)}):
        states = [state_root()]
        env = {livecheck.OUTER_CONFIG: str(config_path()), livecheck.OUTER_STATE: str(states[0]), "XDG_STATE_HOME": str(states[0] / "live-checks" / "a" / "state")} if inside else {}
        with mock.patch.dict(os.environ, env):
            states += [state_root()] if inside else []
            for state in states:
                for name in ("a-b--check-1", "b--check-1", "b--check-2"):  # its own, one whose name ends its own, and another
                    (state / "runs" / name).mkdir(parents=True)
            return agent_settings(Path("/w"), base="main", run_folder=RunFolder(states[-1] / "runs" / "a-b--check-1", checker=True))


def samples(rule: str) -> list[str]:
    """Commands that a rule takes: one with an x for each *, and the bare one where the only * ends the rule after a space."""
    text = rule[len("Bash("):-1]
    bare = [text[:-2]] if text.endswith(" *") and text.count("*") == 1 and " " in text[:-2] else []
    return [text.removesuffix(":*").replace("*", "x"), *bare]


def hooks(settings: dict) -> list[str]:
    return [hook["command"] for group in settings["hooks"]["PreToolUse"] if group["matcher"] == "Bash" for hook in group["hooks"]]


class Rules(unittest.TestCase):
    def setUp(self):
        self.flag = Path(tempfile.mkdtemp()) / "flag.json"

    def write(self, deny: list[str]) -> Path:
        self.flag.write_text(json.dumps({"permissions": {"deny": deny}}))
        return self.flag

    def assert_all(self, code: int, deny: list[str], *commands: str):
        flag = self.write(deny)
        for command in commands:
            for form in spaced(command):
                self.assertEqual(guard(flag, call(form))[0], code, form)

    def test_every_rule_holds_in_every_spacing(self):
        lists = {
            "run agent": agent_settings(Path("/w"), base="main"),
            "Lead": json.loads((lead(True) / LEAD_FLAG).read_text()),
            "Principal": json.loads((lead(False) / LEAD_FLAG).read_text()),
            "Principal that acts on work items": json.loads((lead(False, "[ai]") / LEAD_FLAG).read_text()),
            "second check": checker(inside=False),
            "second check inside a live check": checker(inside=True),
            "no_writes": launch_profile({"no_writes": True, "deny": ["Bash(npm publish:*)"]}, Path("/w"), skills=False).settings,
        }
        self.assertLessEqual(set(tools.WORK_ITEM_KEEPS), set(lists["Principal that acts on work items"]["permissions"]["deny"]))
        seen = set()
        for name, settings in lists.items():
            deny = settings["permissions"]["deny"]
            rules = {rule for rule in deny if rule.startswith("Bash(") and " " in rule}
            self.assertTrue(rules - seen, name)
            missed = []
            for rule in rules - seen:
                alone = self.write([rule])
                forms = [form for command in samples(rule) for form in spaced(command)]
                missed += [(rule, form) for form in forms if guard(alone, call(form))[0] != 2]
            # An & ends a command and a tab is read as a space, so a rule with either holds through its neighbour in the list.
            whole = self.write(deny)
            self.assertEqual([form for _, form in missed if guard(whole, call(form))[0] != 2], [], name)
            self.assertEqual([rule for rule, _ in missed if "&" not in rule and "\t" not in rule], [], name)
            seen |= rules

    def test_a_command_with_no_more_words_is_refused_where_its_rule_ends_in_a_space_and_a_star(self):
        deny = agent_settings(base="main")["permissions"]["deny"]
        self.assert_all(2, deny, "gh pr close", "cd /w && gh pr close", "(gh pr close)", "gh pr close && ls")
        flag = self.write(deny)
        for gap in GAPS.values():
            for command in (f"gh pr close{gap}", f"gh pr close{gap}&& ls"):
                self.assertEqual(guard(flag, call(command))[0], 2, command)
        self.assert_all(0, deny, "gh pr closed", "gh pr")
        self.assert_all(0, ["Bash(* --help *)"], "npm run --help")  # Claude Code takes the bare form only where the rule has one *

    def test_a_quoted_base_push_is_refused(self):
        self.assert_all(2, agent_settings(base="main")["permissions"]["deny"], "git push origin 'main'", 'git push origin "main"', "git push origin 'HEAD:main'", "git push origin main 2>&1")

    def test_a_joined_line_in_the_quotes_of_a_shell_is_refused(self):
        deny = agent_settings(base="main")["permissions"]["deny"]
        for shell in ("sh -c", "bash -c", "bash -lc", "zsh -c"):
            self.assert_all(2, deny, *(f"{shell} '{inner}'" for inner in ("git push --force", "git push origin main", "kill 0", "workshop approve r/5", "herdr pane run 1-2 x")))

    def test_a_command_inside_a_longer_one_is_refused(self):
        self.assert_all(
            2, agent_settings()["permissions"]["deny"],
            "cd /w && git push --force", "true | git push --force", "true & git push --force", "true\ngit push --force", "# it's\ngit push --force", "FOO='a b' git push --force", "sudo env A=1 git push --force",
            "(git push --force)", 'echo "$(git push --force)"', "echo `git push --force`", "if true; then git push --force; fi", "case x in x) git push --force;; esac", "f() { git push --force; }",
            "cat <<'EOF'\nit's\nEOF\ngit push --force", "echo $((1<<2))\ngit push --force",
            "case x in (x) git push --force;; esac", "function f { git push --force; }", "A=$(echo 'a b') git push --force", "A=$(echo $(echo $(echo $(echo $(echo a))))) git push --force", "A=\\' git push --force",
        )

    def test_odd_spacing_counts_in_the_name_of_a_function_and_in_quotes(self):
        flag = self.write(agent_settings()["permissions"]["deny"])
        for command in ("f  () { git push --force; }", "sh -c 'git  push --force'"):
            self.assertEqual(guard(flag, call(command))[0], 2, command)
        self.assertEqual(list(spacing.commands("echo 'a  b' && ls")), ["echo 'a  b' ", " ls"])

    def test_what_the_rules_allow_still_runs(self):
        reads = ("workshop decisions 2>&1", "workshop digest > /tmp/d.txt", "workshop reconcile 2>/dev/null")
        self.assert_all(0, agent_settings(Path("/w"), base="main")["permissions"]["deny"], *SINGLE, *NAMED, *reads, "git status", "git push origin feature/main")

    def test_text_that_runs_nothing_is_no_command(self):
        flag = self.write(agent_settings(base="main")["permissions"]["deny"])
        for command in (
            "cat > n.md <<'EOF'\ngit  push --force\nEOF",
            "cat <<-EOF\n\tgit  push --force\n\tEOF",
            "git commit -m \"$(cat <<'EOF'\nit's  a \"fix\"; git  push --force\ngit  push --force\nEOF\n)\"",
            'git commit -m "one  two; git  push --force"',
            "git commit -m 'one  two\ngit  push --force'",
            "echo  a # it's; git  push --force",
            "echo  a \\; git  push --force",
            "python3 - <<'EOF'\nif x:\n    kill = 1 + \\\n        0\nEOF",
        ):
            self.assertEqual(guard(flag, call(command)), (0, ""), command)

    def test_what_allow_or_a_grant_lifts_passes_in_every_spacing(self):
        with mock.patch.object(tools, "AGENT_ALLOW", ["workshop retry"]):
            deny = agent_settings(grant=("start",))["permissions"]["deny"]
            self.assert_all(0, deny, "workshop retry r/5", "workshop start r 5")
            self.assert_all(2, deny, "workshop approve r/5")

    def test_a_rule_that_ends_in_a_colon_and_a_star_takes_whole_words(self):
        self.assert_all(2, ["Bash(npm publish:*)"], "npm publish", "npm publish --tag x")
        self.assert_all(0, ["Bash(npm publish:*)"], "npm publish-check x")


class OddInput(unittest.TestCase):
    def test_a_call_with_nothing_to_judge_passes(self):
        flag = Path(tempfile.mkdtemp()) / "flag.json"
        flag.write_text('{"permissions": {"deny": ["Bash(git push --force*)"]}}')
        for stdin in ("", "{}", '{"tool_name": "Bash"}', '{"tool_name": "Bash", "tool_input": {"command": 5}}', '{"tool_name": "Read", "tool_input": {"command": "git  push --force"}}', call("echo  'it")):
            self.assertEqual(guard(flag, stdin)[0], 0, stdin)
        self.assertEqual(guard(flag, call('git  push --force "it'))[0], 2)

    def test_a_guard_that_cannot_tell_refuses(self):
        flag = Path(tempfile.mkdtemp()) / "flag.json"
        for text in (None, "not json", "[]", '{"permissions": {"deny": [5]}}'):
            if text is not None:
                flag.write_text(text)
            code, said = guard(flag, call("git  status"))
            self.assertEqual((code, said[:9]), (2, "Refused: "), text)
        flag.write_text("{}")
        self.assertEqual(guard(flag, call("(" * 20_000 + "x  y"))[0], 2)
        self.assertEqual(guard(flag, "not json")[0], 2)

    def test_a_long_script_is_judged_quickly(self):
        flag = Path(tempfile.mkdtemp()) / "flag.json"
        flag.write_text(json.dumps(agent_settings(base="main")))
        start = time.monotonic()
        self.assertEqual(guard(flag, call("\n".join(f"echo  {n}  'a b' > /tmp/{n}" for n in range(4000))))[0], 0)
        self.assertLess(time.monotonic() - start, 5)

    def test_a_refusal_is_counted_as_one_of_the_guard(self):
        for hook in (GUARD_HOOK, f"{GUARD_HOOK} '/a b/flag.json'"):
            self.assertRegex(f"PreToolUse:Bash hook error: [{hook}]: Refused: x", DENIALS["guard"])


class Sessions(unittest.TestCase):
    """Runs the hook that each start writes, as Claude Code does."""

    def assert_guarded(self, settings: dict, project: Path = Path("/")):
        env = os.environ | {"CLAUDE_PROJECT_DIR": str(project), "WORKSHOP_CONFIG": str(self.config), "PATH": f"{PLUGIN / 'bin'}{os.pathsep}{os.environ['PATH']}"}
        for command, wanted in (("git  push --force", 2), ("git push \\\n--force", 2), ("git  status", 0)):
            codes = [subprocess.run(["sh", "-c", hook], input=call(command), env=env, capture_output=True, text=True).returncode for hook in hooks(settings)]
            self.assertEqual(max(codes), wanted, command)

    def setUp(self):
        self.config = Path(tempfile.mkdtemp()) / "config.toml"
        self.config.write_text("[repos]\n")

    def test_a_run_agent_at_launch_and_on_a_resume(self):
        work = repo()
        flag, _, _ = started(Tools(), work, False)
        self.assert_guarded(json.loads(flag.read_text()))
        self.assert_guarded(json.loads((work / LOCAL_SETTINGS).read_text()), work)

    def test_a_talk(self):
        files = Path(tempfile.mkdtemp()) / "a b"
        files.mkdir()
        with mock.patch("workshop.tools.run"):
            Tools().talk("p1", files, "hello")
        self.assert_guarded(json.loads((files / "talk-settings.json").read_text()))

    def test_both_kinds_of_lead_in_both_files(self):
        for workstream in (True, False):
            home = lead(workstream)
            flagged, local = (json.loads((home / name).read_text()) for name in (LEAD_FLAG, LOCAL_SETTINGS))
            self.assertEqual(hooks(flagged), hooks(local))  # Claude Code runs two hooks with the same command once
            self.assert_guarded(local, home)

    def test_a_one_off_call(self):
        real, found = subprocess.run, []

        def run(argv, **options):
            if argv[0] == "claude":
                found.append(settings_file(argv))
                with mock.patch("workshop.tools.subprocess.run", real):
                    self.assert_guarded(json.loads(found[-1].read_text()))
                return OK
            return real(argv, **options)

        for allowed in (["Bash"], ["Bash", "mcp__slack__search"]):
            with mock.patch("workshop.tools.subprocess.run", side_effect=run):
                Tools().claude("hi", "haiku", allowed)
        self.assertEqual(len(found), 2)


if __name__ == "__main__":
    unittest.main()
