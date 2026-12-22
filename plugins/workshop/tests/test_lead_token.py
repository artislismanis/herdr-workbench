import isolation  # noqa: F401
import contextlib
import io
import json
import os
import shlex
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cli_patch import cli_patch  # noqa: E402

from workshop import launch  # noqa: E402
from workshop.__main__ import main  # noqa: E402
from workshop.doctor import _repo, LEAD_UNCHECKED, Result, doctor, lead_login, lead_token_checks, token_file  # noqa: E402
from workshop.tools import BOARD, Tools, token_env  # noqa: E402

LEAD = "lead-token-for-tests"
SPACES = {"result": {"workspaces": [{"workspace_id": "w2", "label": BOARD}]}}
MADE = {"result": {"root_pane": {"pane_id": "w2:p5"}}}


class Config(unittest.TestCase):
    def test_the_lead_file_gives_one_token_and_is_checked_like_the_others(self):
        found = Path(tempfile.mkdtemp()) / "lead"
        found.write_text(f"{LEAD}\n")
        self.assertEqual(launch.lead_token({"github": {"lead_token_file": str(found)}}), LEAD)
        self.assertEqual((launch.lead_token({"github": {}}), launch.lead_token({})), ("", ""))
        for text in (None, "", f"{LEAD} more"):
            found.unlink(missing_ok=True)
            if text is not None:
                found.write_text(text)
            with self.assertRaisesRegex(ValueError, "github.lead_token_file: ") as bad:
                launch.lead_token({"github": {"lead_token_file": str(found)}})
            self.assertNotIn(LEAD, str(bad.exception))


class Tabs(unittest.TestCase):
    def open(self, tools, workstream=False):
        folder = tempfile.mkdtemp()
        lead = Path(folder) / "lead"
        with mock.patch.object(Tools, "open_board"), mock.patch("workshop.tools.run_json", side_effect=[SPACES, MADE] if workstream else [SPACES, {"result": {"tabs": []}}, MADE]), mock.patch("workshop.tools.run") as called, mock.patch("workshop.tools.Path.home", return_value=Path(folder)), mock.patch("workshop.tools.permission_mode", return_value="auto"):
            if workstream:
                tools.open_workstream_lead(lead, "brief", [], [], "Lead x")
            else:
                tools.open_lead(lead)
        flag = Path(shlex.split(called.call_args.args[4])[2])
        return lead / ".claude" / "settings.local.json", flag, called.call_args.args[4]

    def test_the_lead_and_a_workstream_lead_hold_the_token_in_both_settings_files(self):
        for workstream in (False, True):
            local, flag, _ = self.open(Tools(lead_token=LEAD), workstream)
            for path in (local, flag):
                self.assertEqual({k: v for k, v in json.loads(path.read_text())["env"].items() if k in token_env(LEAD)}, token_env(LEAD), (workstream, path.name))
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600, (workstream, path.name))

    def test_without_the_key_the_launch_and_settings_are_what_they_were(self):
        local, flag, typed = self.open(Tools("agent-token-for-tests", "read-token-for-tests"))
        for path in (local, flag):
            self.assertFalse(set(token_env(LEAD)) & set(json.loads(path.read_text()).get("env", {})))
        self.assertEqual(typed, f"claude --settings {shlex.quote(str(flag))} --name Lead")

    def test_the_token_is_never_in_the_command_typed_into_the_pane(self):
        self.assertNotIn(LEAD, self.open(Tools(lead_token=LEAD))[2])
        self.assertEqual(Tools(lead_token=LEAD).redacted(f"saw {LEAD}"), "saw <token>")


class Commands(unittest.TestCase):
    """A workshop command run from the Lead keeps the token in its environment, and each gh call it makes carries it."""

    def test_a_merge_a_mark_ready_and_a_branch_update_use_the_token_of_the_shell(self):
        folder = Path(tempfile.mkdtemp())
        seen = folder / "seen"
        gh = folder / "gh"
        gh.write_text(f'#!/bin/sh\nprintf "%s\\n" "$GH_TOKEN" >> {seen}\nif [ "$2" = view ]; then echo \'{{"squashMergeAllowed": true, "mergeCommitAllowed": false, "rebaseMergeAllowed": false}}\'; fi\n')
        gh.chmod(0o755)
        url = "https://github.com/o/r/pull/1"
        with mock.patch.dict(os.environ, {"PATH": f"{folder}:{os.environ['PATH']}", "GH_TOKEN": LEAD}):
            tools = Tools(lead_token=LEAD)
            tools.merge(url, True, "abc")
            tools.mark_ready(None, url)
            tools.update_branch(url, "abc")
        self.assertEqual(set(seen.read_text().split()), {LEAD})
        self.assertGreaterEqual(len(seen.read_text().split()), 4)


class Doctor(unittest.TestCase):
    def test_the_file_is_checked_and_a_doctor_run_with_the_token_says_so(self):
        path = Path(tempfile.mkdtemp()) / "lead"
        path.write_text(LEAD)
        path.chmod(0o644)
        self.assertIn("warning: others can read", token_file(path, "Lead token file").note)
        with mock.patch.dict(os.environ, {"GH_TOKEN": LEAD}):
            self.assertIn("warning:", lead_login(LEAD).note)
        with mock.patch.dict(os.environ, {"GH_TOKEN": "other"}):
            self.assertEqual(lead_login(LEAD).note, "")

    def test_the_checks_only_read_and_dry_run(self):
        sent = []

        def call(argv, cwd=None, token="", stdin=""):
            sent.append(argv)
            import subprocess
            return subprocess.CompletedProcess(argv, 0, "HTTP/2.0 200 OK\ngithub-authentication-token-expiration: 2999-01-01 00:00:00 UTC\n", "")

        with mock.patch("workshop.doctor.github_repo", return_value="o/r"), mock.patch("workshop.doctor._call", side_effect=call), mock.patch("workshop.doctor.git_uses_token", return_value=Result("r git uses the Lead token", True)):
            found = list(lead_token_checks("r", Path("/r"), LEAD))
        self.assertEqual([r.ok for r in found], [True] * 4)
        self.assertIn("the token expires 2999-01-01", found[0].note)
        self.assertEqual(len(sent), 2)
        self.assertEqual(sent[0], ["gh", "api", "-i", "repos/o/r"])
        self.assertEqual(sent[1][:3], ["git", "push", "--dry-run"])
        self.assertIn(LEAD_UNCHECKED, found[-1].note)
        self.assertNotIn(LEAD, repr(found))

    def test_a_failed_read_and_a_failed_push_fail_their_results(self):
        import subprocess

        def call(argv, cwd=None, token="", stdin=""):
            if argv[0] == "git":
                return subprocess.CompletedProcess(argv, 1, "", "denied")
            return subprocess.CompletedProcess(argv, 1, "HTTP/2.0 404 Not Found\n", "Not Found")

        with mock.patch("workshop.doctor.github_repo", return_value="o/r"), mock.patch("workshop.doctor._call", side_effect=call), mock.patch("workshop.doctor.git_uses_token", return_value=Result("r git uses the Lead token", True)):
            found = list(lead_token_checks("r", Path("/r"), LEAD))
        self.assertEqual([r.ok for r in found], [False, True, False, True])

    def test_a_repo_gets_the_lead_checks_only_with_the_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".git").mkdir()
            passed = Result("p", True)
            with mock.patch("workshop.doctor.pipelines", return_value=(passed, [])), mock.patch("workshop.doctor.source_check", return_value=passed), mock.patch("workshop.doctor.github_repo", return_value="o/r"), mock.patch("workshop.doctor.subprocess.run"), mock.patch("workshop.doctor.Tools.file_at", return_value=None), mock.patch("workshop.doctor.lead_token_checks", return_value=[Result("r Lead", True)]) as checks:
                _repo("r", {"path": tmp}, {}, [])
                checks.assert_not_called()
                found = _repo("r", {"path": tmp}, {}, [], lead=LEAD)
            checks.assert_called_once_with("r", Path(tmp), LEAD)
            self.assertIn("r Lead", [r.name for r in found])

    def test_the_whole_doctor_checks_the_file_and_hides_the_token(self):
        path = Path(tempfile.mkdtemp()) / "lead"
        path.write_text(LEAD)
        path.chmod(0o600)
        shown = [Result("r launch", False, f"saw {LEAD}", f"saw {LEAD}")]
        with mock.patch("workshop.doctor._repo", side_effect=lambda *args: [args[9](r) for r in shown]) as repo, mock.patch("workshop.doctor.unresolved", return_value=[]), mock.patch("workshop.doctor._tools", return_value=[]), mock.patch("workshop.doctor._try", return_value=Result("x", True)), mock.patch("workshop.doctor.models", return_value=[]):
            found = doctor({"github": {"lead_token_file": str(path)}, "repos": {"r": {}}}, lead=LEAD)
        self.assertIn("Lead token file", [r.name for r in found])
        self.assertEqual(repo.call_args.args[7], LEAD)
        self.assertNotIn(LEAD, repr(found))


class Wiring(unittest.TestCase):
    """The command line reads the key, stops on a bad file, and hands the token to the tools and the doctor."""

    def run_main(self, text, argv):
        folder = Path(tempfile.mkdtemp())
        config = folder / "config.toml"
        config.write_text(text, encoding="utf-8")
        err = io.StringIO()
        with mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(config), "XDG_STATE_HOME": str(folder)}), cli_patch("Engine"), cli_patch("Tools") as tools, cli_patch("doctor", return_value=[]) as checked, contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = main(argv)
        return code, err.getvalue(), tools, checked

    def test_the_token_reaches_the_tools_and_the_doctor(self):
        found = Path(tempfile.mkdtemp()) / "lead"
        found.write_text(LEAD)
        code, _, tools, checked = self.run_main(f'[github]\nlead_token_file = "{found}"\n', ["doctor", "--no-launch"])
        self.assertEqual(code, 0)
        self.assertEqual(tools.call_args.args, ("", "", LEAD))
        self.assertEqual(checked.call_args.args[-2], LEAD)

    def test_a_bad_file_stops_the_command_before_the_tools_are_made(self):
        code, err, tools, checked = self.run_main('[github]\nlead_token_file = "/nonexistent/lead"\n', ["doctor"])
        self.assertEqual(code, 1)
        self.assertIn("github.lead_token_file", err)
        tools.assert_not_called()
        checked.assert_not_called()


if __name__ == "__main__":
    unittest.main()
