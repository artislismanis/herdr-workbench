import isolation  # noqa: F401
import contextlib
import io
import json
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import __main__ as command  # noqa: E402
from workshop.shell import Unanswered  # noqa: E402
from workshop.tools import Tools, agent_settings  # noqa: E402

SPACES = {"result": {"workspaces": [{"workspace_id": "w2", "label": "workshop"}]}}


class Start(unittest.TestCase):
    def test_a_fresh_session_with_the_leads_deny_list_and_no_last_talk(self):
        made = {"result": {"root_pane": {"pane_id": "w2:p5"}}}
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder) / "state" / "lead" / "repo--DE-1"
            talks = Path(folder) / ".claude" / "projects" / "".join(c if c.isalnum() else "-" for c in str(home))
            talks.mkdir(parents=True)
            (talks / "a.jsonl").write_text("{}")  # an earlier talk, which this start must not continue
            with mock.patch.object(Tools, "open_board"), mock.patch("workshop.tools.run_json", side_effect=[SPACES, made]), mock.patch("workshop.tools.run") as called, mock.patch("workshop.tools.Path.home", return_value=Path(folder)):
                pane = Tools().open_workstream_lead(home, "The briefing.", [], [], "Lead repo--DE-1")
                expected = agent_settings(home, [], acting=False, changes_nothing=True)["permissions"]["deny"]
            kept = json.loads((home / ".claude" / "settings.local.json").read_text())
            typed = shlex.split(called.call_args.args[4])
            self.assertEqual((home / "CLAUDE.md").read_text(), "The briefing.")
        self.assertEqual(pane, "w2:p5")
        self.assertEqual(typed[:2], ["claude", "--settings"])
        self.assertEqual(typed[3:], ["--name", "Lead repo--DE-1"])  # its own name, and no --continue
        self.assertEqual(kept["permissions"]["deny"], expected)  # every rule, the Edit ones that keep the record and its settings out of reach included


class PaneExists(unittest.TestCase):
    def asked(self, code, stderr):
        return mock.patch("workshop.tools.herdr_run", return_value=subprocess.CompletedProcess([], code, "", stderr))

    def test_found_gone_and_cannot_tell(self):
        with self.asked(0, ""):
            self.assertTrue(Tools().pane_exists("p1"))
        with self.asked(1, json.dumps({"error": {"code": "pane_not_found"}})):
            self.assertFalse(Tools().pane_exists("p1"))
        with self.asked(1, json.dumps({"error": {"code": "no_server"}})), self.assertRaises(Unanswered):
            Tools().pane_exists("p1")


class Dispatch(unittest.TestCase):
    def run_main(self, *argv):
        with mock.patch.object(command, "config", return_value={"repos": {}}), mock.patch.object(command, "config_path", return_value=Path(__file__)), mock.patch.object(command, "state_root", return_value=Path(tempfile.gettempdir())), mock.patch.object(command, "Engine"), mock.patch.object(command, "waited", side_effect=lambda root, run: run()), mock.patch("workshop.workstream_lead.switch", return_value="switched") as switch, mock.patch("workshop.workstream_lead.open_session", return_value="opened") as opened, contextlib.redirect_stdout(io.StringIO()) as said:
            code = command.main(["workstream", *argv])
        return code, said.getvalue().strip(), switch, opened

    def test_on_off_and_open_reach_the_workstream_lead(self):
        code, said, switch, opened = self.run_main("on", "DE-1", "3")
        self.assertEqual((code, said), (0, "switched"))
        self.assertEqual(switch.call_args.args[2:], ("DE-1", True, 3.0))
        self.assertEqual(self.run_main("off", "DE-1")[2].call_args.args[2:], ("DE-1", False, None))
        code, said, _, opened = self.run_main("open", "DE-1")
        self.assertEqual((code, said), (0, "opened"))
        self.assertEqual(opened.call_args.args[2], "DE-1")
        self.assertEqual(self.run_main("bogus", "DE-1")[0], 2)


if __name__ == "__main__":
    unittest.main()
