import isolation  # noqa: F401
import contextlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.tools import ToolError, Tools, agent_settings  # noqa: E402

OK = subprocess.CompletedProcess([], 0, json.dumps({"result": "ok", "usage": {}}), "")


def settings_file(argv):
    return Path(argv[argv.index("--settings") + 1])


@contextlib.contextmanager
def reading(reply=OK):
    """Stands in for `claude`, and keeps the settings of each call. They are read while it runs, as the file goes after."""
    found = []

    def run(argv, **options):
        found.append(json.loads(settings_file(argv).read_text(encoding="utf-8")))
        return reply

    with mock.patch("workshop.tools.subprocess.run", side_effect=run) as called:
        yield called, found


class SettingsFile(unittest.TestCase):
    def call(self, reply=OK, tools=Tools(), **options):
        """Makes one call. Returns what was seen of its settings file while it ran."""
        seen = {}

        def run(argv, **kwargs):
            path = settings_file(argv)
            seen.update(argv=argv, path=path, text=path.read_text(encoding="utf-8"), mode=stat.S_IMODE(path.stat().st_mode))
            if isinstance(reply, Exception):
                raise reply
            return reply

        with mock.patch("workshop.tools.subprocess.run", side_effect=run):
            try:
                tools.claude("hi", "haiku", ["Read"], **options)
            except ToolError as failed:
                seen["failed"] = str(failed)
        return seen

    def test_a_call_gives_the_path_of_a_private_file_that_goes_after_it(self):
        token = "token-for-tests"
        seen = self.call(tools=Tools(token), writes=True)
        self.assertNotIn("permissions", " ".join(seen["argv"]))
        self.assertIn("permissions", json.loads(seen["text"]))
        self.assertEqual(seen["mode"], 0o600)
        self.assertNotIn(token, seen["text"])
        self.assertFalse(seen["path"].exists())

    def test_each_call_has_a_file_of_its_own(self):
        self.assertNotEqual(self.call()["path"], self.call()["path"])

    def test_the_file_goes_after_a_call_that_fails(self):
        for name, reply in (
            ("claude cannot start", FileNotFoundError("claude")),
            ("past its time limit", subprocess.TimeoutExpired("claude", 1)),
            ("not JSON", subprocess.CompletedProcess([], 1, "oops", "")),
            ("is_error", subprocess.CompletedProcess([], 0, json.dumps({"is_error": True, "result": "no"}), "")),
        ):
            with self.subTest(name):
                seen = self.call(reply)
                self.assertIn("claude failed", seen["failed"])
                self.assertFalse(seen["path"].exists())

    def test_a_file_that_cannot_be_written_fails_the_call(self):
        state = Path(tempfile.mkdtemp())
        (state / "workshop").mkdir()
        (state / "workshop" / "agent-settings").write_text("in the way")
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(state)}), mock.patch("workshop.tools.subprocess.run") as called, self.assertRaises(ToolError):
            Tools().claude("hi", "haiku", [])
        called.assert_not_called()

    def test_the_deny_rules_are_those_of_an_agent_less_the_bases(self):
        wanted = agent_settings(bases=False)
        with reading() as (_, found):
            Tools().claude("hi", "haiku", ["Read"])
            Tools().claude("hi", "haiku", ["mcp__slack__search"])
        self.assertEqual(found[0]["permissions"], wanted["permissions"])
        self.assertEqual(found[1]["permissions"]["deny"], [rule for rule in wanted["permissions"]["deny"] if rule != "mcp__*"])


class LongHome(unittest.TestCase):
    def test_a_call_starts_with_a_home_path_of_200_characters(self):
        home = tempfile.mkdtemp()
        home = Path(home, "h" * (200 - len(home) - 1))
        stand_in = home / "bin" / "claude"
        stand_in.parent.mkdir(parents=True)
        stand_in.write_text('''#!/usr/bin/env python3
import json, sys
with open(sys.argv[sys.argv.index("--settings") + 1]) as given:
    print(json.dumps({"result": len(given.read()), "usage": {}}))
''')
        stand_in.chmod(0o755)
        self.assertEqual(len(str(home)), 200)
        with mock.patch.dict(os.environ, {"HOME": str(home), "XDG_STATE_HOME": str(home / ".local" / "state"), "PATH": f"{stand_in.parent}{os.pathsep}{os.environ['PATH']}"}):
            for name in ("WORKSHOP_REPOS", "WORKSHOP_PIPELINES", "WORKSHOP_PROMPTS"):  # their own folders would not grow with the home path
                os.environ.pop(name, None)
            size = Tools().claude("hi", "haiku", [])["result"]
        self.assertGreater(size, 128 * 1024)


if __name__ == "__main__":
    unittest.main()
