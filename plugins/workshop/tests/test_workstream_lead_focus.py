import isolation  # noqa: F401
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case  # noqa: E402

from workshop import workstream_lead, workstreams  # noqa: E402
from workshop.tools import Tools  # noqa: E402

CFG = {"repos": {"repo": {"source": "github", "path": "."}}}


class Herdr:
    """One board workspace, whose tabs each hold one pane, and which tab is in front."""

    def __init__(self):
        self.tabs, self.front = [("w2:t1", "Dashboard", "w2:p1")], "w2:t1"

    def __call__(self, argv, **kwargs):
        argv = list(argv)
        ids = {pane: tab for tab, _, pane in self.tabs}
        found = {}
        match argv[1:3]:
            case ["workspace", "list"]:
                found = {"workspaces": [{"workspace_id": "w2", "label": "workshop"}]}
            case ["tab", "list"]:
                found = {"tabs": [{"tab_id": t, "label": label, "workspace_id": "w2", "focused": t == self.front} for t, label, _ in self.tabs]}
            case ["pane", "list"]:
                found = {"panes": [{"pane_id": p, "tab_id": t, "workspace_id": "w2"} for t, _, p in self.tabs]}
            case ["pane", "get"]:
                if argv[3] not in ids:
                    return subprocess.CompletedProcess(argv, 1, "", json.dumps({"error": {"code": "pane_not_found"}}))
                found = {"pane": {"pane_id": argv[3], "tab_id": ids[argv[3]], "workspace_id": "w2"}}
            case ["tab", "create"]:
                n = len(self.tabs) + 1
                self.tabs.append((f"w2:t{n}", argv[argv.index("--label") + 1], f"w2:p{n}"))
                self.front = f"w2:t{n}"
                found = {"tab": {"tab_id": f"w2:t{n}"}, "root_pane": {"pane_id": f"w2:p{n}", "tab_id": f"w2:t{n}"}}
            case ["tab", "focus"]:
                self.front = argv[3]
            case ["agent", "focus"]:
                self.front = ids[argv[3]]
        return subprocess.CompletedProcess(argv, 0, json.dumps({"result": found}), "")


class Focus(Case):
    def test_a_second_open_brings_the_sessions_tab_to_the_front(self):
        herdr = Herdr()
        with tempfile.TemporaryDirectory() as home, mock.patch("subprocess.run", side_effect=herdr), mock.patch("workshop.shell._run_bounded", side_effect=lambda argv, *rest: herdr(argv)), mock.patch.object(Tools, "open_board"), mock.patch("workshop.tools.Path.home", return_value=Path(home)):
            self.engine.tools = Tools()
            self.engine.throttle.hold_new = lambda active: ""
            workstreams.split(self.engine.store, "repo", [("DE-1", ""), ("DE-2", "DE-1")], "The design.")
            workstream_lead.switch(self.engine, CFG, "repo/DE-1", True, None)
            workstream_lead.open_session(self.engine, CFG, "repo/DE-1")
            opened = herdr.front
            self.assertNotEqual(opened, "w2:t1")
            herdr.front = "w2:t1"  # the person goes back to the Dashboard
            self.assertIn("already open", workstream_lead.open_session(self.engine, CFG, "repo/DE-1"))
        self.assertEqual(len(herdr.tabs), 2)
        self.assertEqual(herdr.front, opened)


if __name__ == "__main__":
    unittest.main()
