import isolation  # noqa: F401
import json
import os
import shlex
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import launch  # noqa: E402
from workshop.doctor import Result, doctor, lead_login, lead_token_checks, token_file  # noqa: E402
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
                self.assertEqual(json.loads(path.read_text())["env"], token_env(LEAD), (workstream, path.name))
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600, (workstream, path.name))

    def test_without_the_key_the_launch_and_settings_are_what_they_were(self):
        local, flag, typed = self.open(Tools("agent-token-for-tests", "read-token-for-tests"))
        self.assertNotIn("env", json.loads(local.read_text()))
        self.assertNotIn("env", json.loads(flag.read_text()))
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

        with mock.patch("workshop.doctor.github_repo", return_value="o/r"), mock.patch("workshop.doctor._call", side_effect=call):
            found = lead_token_checks("r", Path("/r"), LEAD)
        self.assertEqual([r.ok for r in found], [True, True])
        self.assertIn("the token expires 2999-01-01", found[0].note)
        self.assertEqual(sent[0], ["gh", "api", "-i", "repos/o/r"])
        self.assertIn("--dry-run", sent[1])
        self.assertNotIn(LEAD, repr(found))

    def test_the_whole_doctor_checks_the_file_and_hides_the_token(self):
        path = Path(tempfile.mkdtemp()) / "lead"
        path.write_text(LEAD)
        path.chmod(0o600)
        shown = [Result("r launch", False, f"saw {LEAD}", f"saw {LEAD}")]
        with mock.patch("workshop.doctor._repo", return_value=shown) as repo, mock.patch("workshop.doctor.unresolved", return_value=[]), mock.patch("workshop.doctor._tools", return_value=[]), mock.patch("workshop.doctor._try", return_value=Result("x", True)), mock.patch("workshop.doctor.models", return_value=[]):
            found = doctor({"github": {"lead_token_file": str(path)}, "repos": {"r": {}}}, lead=LEAD)
        self.assertIn("Lead token file", [r.name for r in found])
        self.assertEqual(repo.call_args.args[-1], LEAD)
        self.assertNotIn(LEAD, repr(found))


if __name__ == "__main__":
    unittest.main()
