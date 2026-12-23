"""`--help` or `-h` as the first word after a command prints its usage and does nothing else."""

import isolation  # noqa: F401
import contextlib
import io
import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workshop import __main__ as cli  # noqa: E402
from workshop import features, tools  # noqa: E402
import test_otel  # noqa: E402

BIN = Path(__file__).resolve().parents[1] / "bin" / "workshop"
SHORTCUTS = re.findall(r"!= ([\w-]+) \]", BIN.read_text(encoding="utf-8"))  # started by bin/workshop itself
NAMES = list(dict.fromkeys([*cli.COMMANDS, *features.gather("COMMANDS", cli.COMMANDS, "__main__.py"), *SHORTCUTS]))


def snapshot(folder):
    return {str(path.relative_to(folder)): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


class Help(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        patch = mock.patch.dict(os.environ, {"HOME": folder.name, "XDG_CONFIG_HOME": f"{folder.name}/.config", "XDG_STATE_HOME": f"{folder.name}/state"})
        patch.start()
        self.addCleanup(patch.stop)

    def configure(self):
        config = self.home / ".config" / "workshop" / "config.toml"
        config.parent.mkdir(parents=True)
        config.write_text(f'[repos.r]\npath = "{self.home}"\n', encoding="utf-8")
        state = self.home / "state" / "workshop"
        state.mkdir(parents=True)
        (state / "events.jsonl").write_text(json.dumps({"at": 1, "type": "resumed", "repo": "r", "key": "7"}) + "\n", encoding="utf-8")

    def ask_each(self):
        self.assertIn("suite", SHORTCUTS)
        self.assertIn("hide-tokens", SHORTCUTS)
        for name in NAMES:
            for flag in ("--help", "-h"):
                with self.subTest(name=name, flag=flag), contextlib.redirect_stdout(io.StringIO()) as out, mock.patch.object(subprocess, "Popen") as outside:
                    code = cli.dispatch([name, flag])
                    said = out.getvalue()
                    self.assertEqual(code, 0)
                    outside.assert_not_called()
                    self.assertTrue(said.startswith("Usage: workshop "), said)
                    self.assertEqual({form.split()[0] for form in cli.forms(said.strip())}, {name})

    def test_each_command_prints_its_usage_and_changes_nothing(self):
        self.configure()
        before = snapshot(self.home)
        self.ask_each()
        self.assertEqual(snapshot(self.home), before)

    def test_help_needs_no_config(self):
        self.ask_each()
        self.assertEqual(snapshot(self.home), {})

    def test_every_form_of_the_command_is_printed(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            cli.dispatch(["follow-ups", "--help"])
        self.assertEqual(out.getvalue(), "Usage: workshop follow-ups [--json] | follow-ups file|skip <number>...\n")

    def test_a_command_that_does_not_exist_still_exits_2(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.dispatch(["nothing", "--help"]), 2)

    def test_a_later_help_stays_in_the_note(self):
        self.configure()
        with mock.patch.object(cli.Engine, "retry") as retry, mock.patch.object(cli.Engine, "explain", return_value=""), mock.patch.object(cli.Store, "find"), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.dispatch(["retry", "7", "see --help"]), 0)
        self.assertIn("see --help", retry.call_args.args)

    def test_the_launcher_prints_usage_for_the_commands_it_starts_itself(self):
        for name in SHORTCUTS:
            for flag in ("--help", "-h"):
                with self.subTest(name=name, flag=flag):
                    done = subprocess.run([str(BIN), name, flag], input="", capture_output=True, text=True)
                    self.assertEqual((done.returncode, done.stdout.split()[:3]), (0, ["Usage:", "workshop", name]), done.stderr)

    def test_help_after_the_suite_separator_reaches_the_program(self):
        program = self.home / "stand-in"
        program.write_text('#!/bin/sh\necho "$@"\n', encoding="utf-8")
        program.chmod(0o755)
        for argv in (["suite", "--", "sh", str(program), "--help"], ["suite", "sh", str(program), "-h"]):
            with self.subTest(argv):
                done = subprocess.run([str(BIN), *argv], capture_output=True, text=True)
                self.assertEqual(done.stdout, f"{argv[-1]}\n", done.stderr)

    def test_a_run_agent_is_still_refused_help_on_an_acting_command(self):
        self.assertTrue(tools.refuses_words(["approve", "--help"]))


class SendPast(test_otel.Telemetry):
    def test_send_past_help_sends_nothing(self):
        config = self.folder / "config.toml"
        config.write_text("[repos]\n", encoding="utf-8")
        self.note("resumed")
        self.set_up()
        with mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(config)}), contextlib.redirect_stdout(io.StringIO()):
            cli.dispatch(["send-past", "--help"])
        self.assertEqual(self.sent(), [])


if __name__ == "__main__":
    unittest.main()
