"""What an agent holds of a GitHub token, and which login its `gh` and `git` use: docs/reference/safety.md. Each test starts an agent as workshop does, then runs commands in a shell set up as Claude Code sets one up."""

import isolation  # noqa: F401
import io
import json
import os
import random
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import tokens  # noqa: E402
from test_lead_token import MADE, SPACES  # noqa: E402
from test_one_off_settings import reading  # noqa: E402
from test_read_token import repo  # noqa: E402
from workshop.__main__ import main  # noqa: E402
from workshop.gh_login import BIN, MADE_UP, ours, token_env, token_of  # noqa: E402
from workshop.tools import Launch, Tools, agent_settings, reviewer_settings  # noqa: E402

BUILD, READ, LEAD, YOURS = "build-token", "read-token", "lead-token", "your-login"
PLUGIN = Path(__file__).resolve().parents[1]
# Finds its login as the real `gh` does, less the keyring: the variables, then the file in its config folder.
FAKE_GH = """#!/bin/sh
login="${GH_TOKEN:-${GITHUB_TOKEN:-$(cat "${GH_CONFIG_DIR:-$HOME/.config/gh}/hosts.yml" 2>/dev/null)}}"
[ -n "$login" ] || { echo "no login" >&2; exit 4; }
if [ "$1 $2" = "auth git-credential" ]; then cat >/dev/null; printf 'username=x\\npassword=%s\\n' "$login"; else echo "$login"; fi
"""
FILL = "printf 'protocol=https\\nhost=github.com\\n\\n' | git credential fill | sed -n s/^password=//p"
DEEP = "[" * 200_000 + "]" * 200_000  # Python raises RecursionError on it, in JSON and in TOML
KINDS = {"builder": BUILD, "reader": READ, "reviewer": READ, "talk": READ, "call": READ, "publisher": BUILD, "lead": LEAD, "workstream": LEAD}


class Case(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.real = self.home / "real"
        for folder in (self.real, self.home / ".config" / "gh", self.home / ".claude" / "sessions"):
            folder.mkdir(parents=True)
        (self.real / "gh").write_text(FAKE_GH, encoding="utf-8")
        (self.real / "gh").chmod(0o755)
        (self.home / ".config" / "gh" / "hosts.yml").write_text(YOURS, encoding="utf-8")
        (self.home / ".gitconfig").write_text(f'[credential "https://github.com"]\n\thelper = \n\thelper = !{self.real}/gh auth git-credential\n', encoding="utf-8")
        self.base = {"PATH": f"{self.real}:/usr/bin:/bin", "HOME": str(self.home), "XDG_STATE_HOME": str(self.home / "state"), "GIT_TERMINAL_PROMPT": "0", "TMPDIR": os.environ["TMPDIR"]}
        self.enterContext(mock.patch.dict(os.environ, self.base))
        for name in ("XDG_CONFIG_HOME", "GH_TOKEN", "GITHUB_TOKEN"):
            os.environ.pop(name, None)
        self.use(BUILD, READ, LEAD)

    def use(self, build="", read="", lead=""):
        self.config = Path(tokens(build, read, lead))
        os.environ["WORKSHOP_CONFIG"] = self.base["WORKSHOP_CONFIG"] = str(self.config)
        self.tools = Tools(build, read, lead)

    def token_file(self, token):
        file = Path(tempfile.mkdtemp()) / "token"
        file.write_text(token, encoding="utf-8")
        return file

    def start(self, kind, before=None):
        """The settings files an agent of this kind starts with, its session id, and the environment and words of its process."""
        home, work = Path(tempfile.mkdtemp()), repo()
        real, seen = subprocess.run, {}

        def run(*args, **options):
            if args[0] != "herdr":
                return real(args, capture_output=True, text=True, check=True, **options).stdout
            seen.update(words=[word for arg in args for word in ([arg] if "\n" in arg else shlex.split(arg))], env=options.get("env") or {})
            return ""

        popen = subprocess.Popen

        def command(argv, **options):
            if argv[0] != "sh":
                return popen(argv, **options)
            seen.update(words=shlex.split(argv[4].partition(" < ")[0]), env={k: v for k, v in options["env"].items() if f"-u {k}" not in argv[7]})
            return mock.Mock(pid=1)

        with mock.patch("workshop.tools.run", side_effect=run), mock.patch("workshop.tools.permission_mode", return_value="auto"), mock.patch.object(Tools, "open_board"):
            if kind in ("builder", "reader"):
                self.tools.start_agent("a", "p1", home, work=work, flag=home / "flags" / "f.json", read_only=kind == "reader", before=before)
                files = [home / "flags" / "f.json", work / ".claude" / "settings.local.json"]
            elif kind == "reviewer":
                with mock.patch("workshop.tools.subprocess.Popen", side_effect=command):
                    self.tools.start_reviewer(home / "x" / "1", self.made(home / "x" / "1", work), "sonnet", "", "main", [], Launch([], {"env": {}}), 60, [])
                files = [reviewer_settings(home / "x" / "1")]
            elif kind == "talk":
                self.tools.talk("p1", home, "hello")
                files = [home / "talk-settings.json"]
            elif kind in ("call", "publisher"):
                with reading() as (called, found):
                    self.tools.claude("hi", "haiku", ["Bash"], writes=kind == "publisher")
                seen.update(words=called.call_args.args[0], env=called.call_args.kwargs["env"])
                return [found[-1]], self.session(seen["words"]) or f"{kind}-1", seen
            else:
                with mock.patch("workshop.tools.run_json", side_effect=[SPACES, MADE] if kind == "workstream" else [SPACES, {"result": {"tabs": []}}, MADE]):
                    self.tools.open_lead(home) if kind == "lead" else self.tools.open_workstream_lead(home, "brief", [], [], "ws")
                files = [home / ".claude" / "settings.flag.json", home / ".claude" / "settings.local.json"]
        return [json.loads(path.read_text(encoding="utf-8")) for path in files], self.session(seen["words"]) or f"{kind}-1", seen

    def made(self, folder, work):
        folder.mkdir(parents=True)
        (folder / "prompt.md").write_text("x", encoding="utf-8")
        return work

    def session(self, words):
        return words[words.index("--session-id") + 1] if "--session-id" in words else ""

    def lines(self, settings, session, env, times=1):
        """What the SessionStart hooks of these settings leave for the shell."""
        file = Path(tempfile.mkdtemp()) / "env"
        file.touch()
        for command in [hook["command"] for group in settings.get("hooks", {}).get("SessionStart", []) for hook in group["hooks"]] * times:
            with mock.patch.dict(os.environ, env | {"CLAUDE_ENV_FILE": str(file)}), mock.patch("sys.stdin", io.StringIO(json.dumps({"session_id": session}))):
                self.assertEqual(main(command.split()[1:]), 0)
        return file

    def shell(self, started, command, yours=None, shell="bash", times=1):
        """A command in the shell of this agent, under a process that Claude Code has a session file for."""
        (settings, *_), session, _ = started
        env = self.base | (yours or {}) | settings.get("env", {})
        file = self.lines(settings, session, env, times)
        under = f'echo \'{{"sessionId": "{session}"}}\' > ~/.claude/sessions/$$.json; {shell} -c {shlex.quote(f". {file}; {command}")}; code=$?; rm ~/.claude/sessions/$$.json; exit $code'
        return subprocess.run(["bash", "-c", under], env=env | {"CLAUDE_CODE_SESSION_ID": session}, cwd=self.home, capture_output=True, text=True, timeout=60)

    def said(self, *args, **options):
        done = self.shell(*args, **options)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.split()


class Starts(Case):
    def test_no_start_and_no_resume_holds_a_token_anywhere(self):
        old = json.dumps({"env": {"GH_TOKEN": BUILD, "GITHUB_TOKEN": "an-older-token", "MINE": "1"}})  # as an older version left it
        for kind in KINDS:
            with self.subTest(kind=kind):
                started = files, session, seen = self.start(kind, old)
                held = json.dumps(files) + json.dumps(seen) + "".join(self.lines(settings, session, settings["env"]).read_text() for settings in files) + self.shell(started, "env").stdout
                for token in (BUILD, READ, LEAD, "an-older-token"):
                    self.assertNotIn(token, held)
                self.assertTrue(all(ours(settings["env"]) for settings in files))
                self.assertFalse({"GH_TOKEN", "GITHUB_TOKEN"} & set(seen["env"]))

    def test_gh_git_and_a_script_use_the_token_of_that_agent(self):
        script = self.home / "script"
        script.write_text("#!/usr/bin/env bash\ngh x\n", encoding="utf-8")
        script.chmod(0o755)
        for kind, token in KINDS.items():
            for shell in filter(shutil.which, ("bash", "zsh")):
                with self.subTest(kind=kind, shell=shell):
                    self.assertEqual(self.said(self.start(kind), f"gh x; {FILL}; {script}", shell=shell), [token] * 3)

    def test_a_resume_from_the_local_settings_gives_the_same_token(self):
        for kind in ("builder", "reader", "lead", "workstream"):
            files, session, seen = self.start(kind)
            self.assertEqual(self.said((files[1:], session, seen), f"gh x; {FILL}"), [KINDS[kind]] * 2, kind)

    def test_who_gets_which_token_for_each_mix_of_keys(self):
        for build, read, builder, reader in ((BUILD, READ, BUILD, READ), (BUILD, "", BUILD, BUILD), ("", READ, YOURS, READ), ("", "", YOURS, YOURS)):
            self.use(build, read)
            for kinds, token in ((("builder", "publisher"), builder), (("reader", "reviewer", "talk", "call"), reader), (("lead", "workstream"), YOURS)):
                for kind in kinds:
                    with self.subTest(build=build, read=read, kind=kind):
                        self.assertEqual(self.said(self.start(kind), f"gh x; {FILL}"), [token] * 2)

    def test_with_no_token_file_a_start_is_what_it_was(self):
        self.use()
        for kind in ("builder", "reader", "talk", "call"):
            files, _, seen = self.start(kind, json.dumps({"env": {"GH_TOKEN": "mine"}}))
            self.assertNotIn("env", files[0], kind)
            self.assertNotIn("SessionStart", files[0]["hooks"], kind)
            self.assertEqual([settings["env"] for settings in files[1:]], [{"GH_TOKEN": "mine"}] * len(files[1:]))
            self.assertNotIn("--session-id" if kind == "call" else "nothing", seen["words"])
        self.assertFalse([rule for rule in agent_settings()["permissions"]["deny"] if "token" in rule and rule.startswith("Read(")])

    def test_the_lead_tab_with_a_token_is_still_refused_the_delivery_label(self):
        with self.config.open("a", encoding="utf-8") as out:
            out.write("[repos.a]\n")
        started = self.start("lead")
        self.assertIn("workshop queue", self.shell(started, "gh issue edit 5 --add-label ai").stderr)
        self.assertEqual(self.said(started, "gh issue edit 5 --add-label bug"), [LEAD])

    def test_a_session_with_no_record_gets_the_token_that_can_do_least(self):
        files, _, seen = self.start("builder")
        self.assertEqual(self.said((files, "after-a-clear", seen), "gh x"), [READ])

    def test_two_agents_in_one_worktree_each_use_their_own(self):
        builder, reader = self.start("builder"), self.start("reader")
        shared = reader[0][1]  # the local settings, which the last start wrote
        self.assertEqual([self.said(([shared], one[1], {}), "gh x") for one in (builder, reader)], [[BUILD], [READ]])

    def test_with_only_the_read_only_key_a_builder_on_the_settings_of_a_reader_uses_your_login(self):
        self.use("", READ)
        builder, reader = self.start("builder"), self.start("reader")
        shared = reader[0][1]
        for command in (f"gh x; {FILL}", Commands.workshop(self, 'print(run("gh", "x"), run("gh", "x"))')):
            self.assertEqual([self.said(([shared], one[1], {}), command) for one in (builder, reader)], [[YOURS] * 2, [READ] * 2])

    def before_the_update(self, *keys):
        """A builder with these keys, under the record an older version wrote. It said "build" for each of them, the ones on your login too."""
        self.use(*keys)
        files, session, seen = self.start("builder")
        records = self.home / "state" / "workshop" / "agent-settings" / "sessions"
        (records.parent / f"{session}.json").write_text(json.dumps({"env": token_env(self.tools.agent_token)}), encoding="utf-8")  # it held the token itself
        (records / session).write_text("build", encoding="utf-8")
        return files, session, seen

    def test_a_builder_from_before_the_update_keeps_your_login(self):
        files, session, seen = self.before_the_update("", READ)
        for config in (None, "[github"):
            if config:
                self.config.write_text(config, encoding="utf-8")
            with self.subTest(config=config):
                self.assertEqual(self.said((files[1:], session, seen), f"gh x; {FILL}"), [YOURS] * 2)

    def test_a_builder_from_before_the_update_never_moves_from_a_token_to_your_login(self):
        files, session, seen = self.before_the_update(BUILD, READ)
        self.assertEqual(self.said((files[1:], session, seen), f"gh x; {FILL}"), [BUILD] * 2)
        self.use("", READ)
        for settings in (files[1], self.start("reader")[0][1]):
            self.assertEqual(self.said(([settings], session, seen), f"gh x; {FILL}"), [READ] * 2)
        self.use()
        self.assertEqual(self.shell((files[1:], session, seen), f"gh x; {FILL}").stdout, "")

    def test_a_builder_from_before_the_update_on_the_settings_of_a_later_login_never_gets_yours(self):
        for keys, config, wanted in ((("", READ), None, [READ] * 2), (("", ""), None, []), (("", READ), "[github", [])):
            _, session, seen = self.before_the_update(BUILD, READ)
            self.use(*keys)
            later = self.start("builder")[0][1]
            self.assertFalse(ours(later.get("env", {})))
            if config:
                self.config.write_text(config, encoding="utf-8")
            with self.subTest(keys=keys, config=config):
                self.assertEqual(self.shell(([later], session, seen), f"gh x; {FILL}").stdout.split(), wanted)

    def test_only_the_settings_a_builder_started_with_show_it_was_on_your_login(self):
        """Each case changes what lies beside the record of a builder that was on your login."""
        def held(settings, text, at):
            settings.write_text(text, encoding="utf-8")
            os.utime(settings, (at, at))

        for name, change in {
            "gone": lambda settings, at: settings.unlink(),
            "of an earlier start": lambda settings, at: held(settings, "{}", at - 60),
            "of a later start": lambda settings, at: held(settings, "{}", at + 60),
            "cut short": lambda settings, at: held(settings, '{"env"', at),
            "of a single call": lambda settings, at: settings.rename(settings.with_name("one-off-1.json")),
            **{f"of the wrong shape: {text}": lambda settings, at, text=text: held(settings, text, at) for text in ("[]", "null", '{"env": null}', '{"env": []}', '{"env": "x"}')},
            "nested too deep": lambda settings, at: held(settings, DEEP, at),
        }.items():
            files, session, seen = self.before_the_update("", READ)
            settings = self.home / "state" / "workshop" / "agent-settings" / f"{session}.json"
            change(settings, (settings.parent / "sessions" / session).stat().st_mtime)
            with self.subTest(settings=name):
                self.assertEqual(self.said((files[1:], session, seen), f"gh x; {FILL}"), [READ] * 2)
            for left in settings.parent.glob("*.json"):
                left.unlink()

    def test_a_builder_whose_keys_are_gone_fails_the_call(self):
        started = self.start("builder")
        self.config.write_text("", encoding="utf-8")
        self.assertEqual(self.shell(started, "gh x").stdout, "")

    def test_a_run_agent_cant_be_recorded_as_a_lead(self):
        self.use(BUILD, "", LEAD)
        _, session, _ = self.start("builder")
        lead = self.start("lead")[0][0]
        self.lines(lead, session, lead["env"])
        self.assertEqual(token_of(session), BUILD)

    def test_a_key_added_later_changes_no_token_of_an_agent_at_work(self):
        self.use(BUILD, "")
        started = {kind: self.start(kind) for kind in ("builder", "reader", "reviewer", "talk")}
        with self.config.open("a", encoding="utf-8") as out:
            out.write(f'read_only_token_file = "{self.token_file(READ)}"\n')
        for kind, one in started.items():
            self.assertEqual(self.said(one, f"gh x; {FILL}"), [BUILD] * 2, kind)

    def test_with_its_own_key_gone_a_reader_never_gets_your_login(self):
        self.use(BUILD, "")
        started = self.start("reader")
        self.config.write_text(f'[github]\nread_only_token_file = "{self.token_file(READ)}"\n', encoding="utf-8")
        self.assertEqual(self.said(started, f"gh x; {FILL}"), [READ] * 2)

    def test_a_reader_that_resumes_on_settings_with_no_token_never_gets_your_login(self):
        broken = "[github"
        for build, config in (("", broken), ("", ""), (BUILD, broken), (BUILD, ""), (BUILD, f"a = {DEEP}")):
            self.use(build, READ if not build else "")
            reader = self.start("reader")
            self.use("", READ)
            shared = self.start("builder")[0][1]  # a builder on your login leaves nothing about a token here
            self.assertFalse(ours(shared.get("env", {})))
            self.config.write_text(config, encoding="utf-8")
            with self.subTest(build=build, config=config[:20]):
                self.assertEqual(self.shell(([shared], reader[1], {}), f"gh x; {FILL}").stdout, "")

    def on_settings_of_your_login(self, kind, *keys):
        """An agent that started with these keys and resumes on the settings a builder on your login left, with both keys in the config."""
        self.use(*keys)
        session = self.start(kind)[1]
        self.use("", READ)
        shared = self.start("builder")[0][1]
        self.assertFalse(ours(shared.get("env", {})))
        self.use(BUILD, READ)
        return ([shared], session, {}), self.home / "state" / "workshop" / "agent-settings" / "sessions" / session

    def test_a_broken_env_file_of_a_session_never_gives_it_your_login(self):
        for kind, keys, wanted in (("reader", (BUILD, READ), READ), ("reader", (BUILD, ""), BUILD), ("builder", (BUILD, READ), BUILD)):
            started, record = self.on_settings_of_your_login(kind, *keys)
            for text in ('{"WORKSHOP', "[]", '{"WORKSHOP_CONFIG": 1}', DEEP):
                record.with_name(f"{record.name}.env").write_text(text, encoding="utf-8")
                with self.subTest(kind=kind, keys=keys, text=text[:30]):
                    self.assertEqual(self.said(started, f"gh x; {FILL}"), [wanted] * 2)

    def test_a_damaged_record_never_gives_your_login(self):
        for name, data, wanted in (("empty", b"", [READ] * 2), ("cut short", b"buil", [READ] * 2), ("not text", b"\xff\xfe", [])):
            started, record = self.on_settings_of_your_login("builder", BUILD, READ)
            record.write_bytes(data)
            with self.subTest(record=name):
                self.assertEqual(self.shell(started, f"gh x; {FILL}").stdout.split(), wanted)

    def test_no_type_of_error_on_a_read_by_the_hook_gives_an_agent_your_login(self):
        class Odd(Exception):
            """A type that no code can name."""

        read = Path.read_text
        files, old, seen = self.before_the_update("", READ)
        resumed, record = self.on_settings_of_your_login("builder", BUILD, READ)
        extra = record.with_name(f"{record.name}.env")
        extra.write_text(json.dumps({"MINE": "1"}), encoding="utf-8")
        for name, started, broken, wanted in (
            ("the record", resumed, record, BUILD),
            ("the .env file", resumed, extra, BUILD),
            ("the config", resumed, self.config, BUILD),
            ("the settings of an old builder", (files[1:], old, seen), record.parents[1] / f"{old}.json", READ),
        ):
            if name.startswith("the settings"):
                self.use("", READ)

            def fails(path, *args, broken=broken, **options):
                if path == broken:
                    raise Odd
                return read(path, *args, **options)

            with self.subTest(broken=name), mock.patch.object(Path, "read_text", fails):
                self.assertEqual(self.said(started, f"gh x; {FILL}"), [wanted] * 2)

    def test_a_session_whose_record_cant_be_made_still_goes_to_the_gh_from_workshop(self):
        with mock.patch("workshop.gh_login.record_new", side_effect=OSError("no space left")):
            self.assertEqual(self.said(self.start("builder"), f"gh x; {FILL}"), [BUILD] * 2)

    def test_a_reader_that_resumes_on_settings_with_no_token_gets_its_own(self):
        self.use("", READ)
        reader, builder = self.start("reader"), self.start("builder")
        self.assertEqual(self.said(([builder[0][1]], reader[1], {}), f"gh x; {FILL}"), [READ] * 2)

    def test_a_builder_on_your_login_keeps_it_when_a_key_is_added(self):
        self.use("", READ)
        builder, reader = self.start("builder"), self.start("reader")
        self.use(BUILD, READ)
        self.assertEqual(self.said(([reader[0][1]], builder[1], {}), f"gh x; {FILL}"), [YOURS] * 2)

    def test_what_a_single_call_leaves_running_keeps_its_token(self):
        for writes, token in ((True, BUILD), (False, READ)):
            with reading() as (called, found):
                self.tools.claude("hi", "haiku", ["Bash"], writes=writes)
            self.assertEqual(self.said(([found[-1]], self.session(called.call_args.args[0]), {}), f"gh x; {FILL}"), [token] * 2)


class Files(Case):
    def test_a_file_that_cant_be_used_fails_the_call_and_a_new_token_is_used_at_once(self):
        started, file = self.start("builder"), self.config.parent / "agent_token_file"
        for text in ("", "secret-one secret-two", None):
            file.unlink()
            if text is not None:
                file.write_text(text, encoding="utf-8")
            for command in ("gh x", FILL):
                done = self.shell(started, command)
                self.assertEqual(done.stdout, "")
                self.assertIn(str(file), done.stderr)
                self.assertNotIn("secret", done.stderr)
            file.write_text("x", encoding="utf-8")
        file.write_text("a-newer-token", encoding="utf-8")
        self.assertEqual(self.said(started, f"gh x; {FILL}"), ["a-newer-token"] * 2)

    def test_each_start_is_refused_a_read_of_every_token_file(self):
        inside = self.home / ".config" / "workshop" / "token"
        self.config.write_text('[github]\nagent_token_file = "~/.config/workshop/token"\nlead_token_file = "/elsewhere/token"\n', encoding="utf-8")
        for kind in KINDS:
            for settings in self.start(kind)[0]:
                deny = settings["permissions"]["deny"]
                for rule in (f"Read(/{inside})", "Read(//elsewhere/token)", "Bash(*/elsewhere/token*)", f"Bash(*{inside}*)", "Bash(*~/.config/workshop/token*)", "Bash(*$HOME/.config/workshop/token*)"):
                    self.assertIn(rule, deny, kind)


class Yours(Case):
    """An agent with a token never acts with your login by a slip."""

    def test_a_variable_of_yours_reaches_no_agent(self):
        yours = {"GH_TOKEN": YOURS, "GITHUB_TOKEN": YOURS}
        for kind, token in KINDS.items():
            self.assertEqual(self.said(self.start(kind), f'gh x; {FILL}; echo "${{GITHUB_TOKEN-unset}}"', yours=yours), [token, token, "unset"], kind)

    def test_no_variable_of_yours_reaches_a_hook_or_an_mcp_server(self):
        yours = {"GH_TOKEN": YOURS, "GITHUB_TOKEN": YOURS}
        for kind in KINDS:
            for settings in self.start(kind)[0]:  # Claude Code gives both the environment of the settings, and none of the shell lines
                seen = subprocess.run(["sh", "-c", 'echo "$GH_TOKEN,$GITHUB_TOKEN"'], env=self.base | yours | settings["env"], capture_output=True, text=True).stdout
                self.assertEqual(seen, f"{MADE_UP},\n", kind)

    def test_a_call_that_misses_the_stand_in_finds_no_login(self):
        started = self.start("builder")
        for command in (f"{self.real}/gh x", f"env -u GIT_CONFIG_COUNT bash -c {shlex.quote(FILL)}"):
            self.assertEqual(self.said(started, command), [MADE_UP], command)
        self.assertEqual(self.shell(started, f"env -u GH_TOKEN {self.real}/gh x").stderr, "no login\n")
        self.assertEqual(self.said(started, 'ls -A "$GH_CONFIG_DIR"'), [])  # where a tool that reads the login of gh by itself looks

    @unittest.skipUnless(shutil.which("gh", path="/usr/bin:/usr/local/bin"), "no real gh here")
    def test_the_real_gh_by_its_full_path_finds_no_login_of_yours(self):
        (self.home / ".config" / "gh" / "hosts.yml").write_text(f"github.com:\n    oauth_token: {YOURS}\n    user: me\n", encoding="utf-8")
        real = shutil.which("gh", path="/usr/bin:/usr/local/bin")
        self.assertEqual(self.said(self.start("reader"), f"{real} auth token"), [MADE_UP])

    def test_no_mix_of_slips_or_variables_changes_the_token(self):
        rng = random.Random(951)
        builder = self.start("builder")
        agents = [(self.start("reader"), READ), (builder, BUILD), (self.start("lead"), LEAD)]
        slips = ["env -u GH_TOKEN", "env -u GITHUB_TOKEN", "env GH_TOKEN=", f"env GH_TOKEN={YOURS}", f"env GITHUB_TOKEN={YOURS}", "env -u GH_CONFIG_DIR", "env WORKSHOP_AGENT_KIND=build", "env KIND=build", f"env CLAUDE_CODE_SESSION_ID={builder[1]}", "env -u CLAUDE_CODE_SESSION_ID", "bash -c '\"$@\"' x"]
        for _ in range(40):
            (started, token), mix = rng.choice(agents), rng.sample(slips, rng.randint(1, 5))
            with self.subTest(token=token, mix=mix):
                self.assertEqual(self.said(started, f"{' '.join(mix)} {rng.choice(['gh x', f'bash -c {shlex.quote(FILL)}'])}"), [token])


class Agree(Case):
    def old(self, build, read, read_only, resumed):
        """The token an agent held before: by flag at a start, and by the hook or else the local settings on a resume. "" is your login."""
        given = read if read and read_only else build
        if not resumed:
            return given
        kept = read if build and read else given
        return (read if read_only else build) or kept if read else kept

    def test_the_old_and_the_new_way_give_each_agent_the_same_token(self):
        rng = random.Random(951)
        for _ in range(60):
            build, read = (rng.choice(["", f"{name}-{rng.getrandbits(40):x}"]) for name in ("b", "r"))
            kind, resumed = rng.choice(["builder", "reader"]), rng.random() < 0.5
            self.use(build, read)
            files, session, _ = self.start(kind)
            settings = files[resumed]
            with self.subTest(build=build, read=read, kind=kind, resumed=resumed):
                routed = str(BIN) in self.lines(settings, session, settings.get("env", {})).read_text()
                self.assertEqual(token_of(session) if routed else "", self.old(build, read, kind == "reader", resumed))

    def test_the_hook_run_again_changes_nothing(self):
        rng = random.Random(951)
        for _ in range(20):
            kind = rng.choice(list(KINDS))
            path = ":".join([*rng.sample(["/opt/a", "/opt/b c", str(BIN), str(BIN.with_name("lead-bin"))], rng.randint(0, 3)), self.base["PATH"]])
            started = self.start(kind)
            with self.subTest(kind=kind, path=path):
                once, more = (self.shell(started, 'echo "$PATH"; command -v gh; env | grep -E "^(GH_|GITHUB_|GIT_CONFIG)" | sort', yours={"PATH": path}, times=times).stdout for times in (1, rng.randint(2, 4)))
                self.assertEqual(once, more)
                self.assertEqual(once.split("\n")[1], str(BIN.with_name("lead-bin" if kind == "lead" else "agent-bin") / "gh"))


class Commands(Case):
    """A `workshop` command acts with the token of the agent that runs it, and the timer with your login."""

    def workshop(self, body):
        script = self.home / f"command-{abs(hash(body))}.py"
        script.write_text(f"import sys\nsys.path.insert(0, {str(PLUGIN)!r})\nimport workshop.__main__ as cli\nfrom pathlib import Path\nfrom workshop.shell import run\nfrom workshop.tools import Tools, clean_env\n\ndef dispatch(*args):\n    {body}\n    return 0\n\ncli.dispatch = dispatch\nsys.exit(cli.main(['status']))\n", encoding="utf-8")
        return f"{sys.executable} {script}"

    def test_its_gh_calls_carry_the_token_of_the_agent_or_your_login(self):
        command = self.workshop('print(run("gh", "x"), run("sh", "-c", "gh x", env=clean_env()))')
        for kind in ("lead", "workstream", "builder", "reader"):
            self.assertEqual(self.said(self.start(kind), command), [KINDS[kind], YOURS], kind)  # a repo command or an agent it starts gets none of it
        done = subprocess.run(["bash", "-c", command], env=self.base, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.stdout.split(), [YOURS] * 2, done.stderr)

    def test_a_repo_command_from_the_lead_gets_nothing_and_what_follows_it_keeps_the_token(self):
        out = self.home / "out"
        then = self.workshop(f'Path({str(out / "then")!r}).write_text(run("gh", "x"))')
        out.mkdir()
        self.said(self.start("lead"), self.workshop(f'Tools().start_command({f"gh x; {FILL}; env"!r}, Path.home(), Path({str(out / "log")!r}), Path({str(out / "code")!r}), then={then!r})'))
        for _ in range(200):
            if (out / "then").exists() and (out / "then").read_text():
                break
            time.sleep(0.05)
        self.assertEqual((out / "then").read_text().split(), [LEAD])
        log = (out / "log").read_text()
        self.assertEqual(log.split()[:2], [YOURS] * 2)
        for name in ("GH_", "GITHUB_", "GIT_CONFIG_", str(BIN)):
            self.assertNotIn(name, log.split("\n", 2)[2])


if __name__ == "__main__":
    unittest.main()
