import isolation  # noqa: F401
import json
import sys
import tempfile
import unittest
from fnmatch import fnmatch
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case  # noqa: E402

from workshop import workstream_lead, workstreams  # noqa: E402
from workshop.tools import Tools  # noqa: E402

CFG = {"repos": {"repo": {"source": "github", "path": "."}}}
SPACES = {"workspaces": [{"workspace_id": "w2", "label": "workshop"}]}


def answer(*argv, **kwargs):
    found = {"workspace": SPACES, "tab": {"tabs": [], "root_pane": {"pane_id": "w2:p5", "tab_id": "w2:t5"}, "tab": {"tab_id": "w2:t5"}}}
    return {"result": found[argv[1]]}


class BriefAlone(Case):
    def test_it_does_not_also_read_the_lead_tabs_brief(self):
        """Claude Code reads the CLAUDE.md of the folder it starts in and of every folder above it, unless claudeMdExcludes names one."""
        homes = []
        with tempfile.TemporaryDirectory() as home, mock.patch.object(Tools, "open_board"), mock.patch("workshop.tools.run_json", side_effect=answer) as asked, mock.patch("workshop.tools.run"), mock.patch("workshop.tools.Path.home", return_value=Path(home)):
            self.engine.tools = Tools()
            self.engine.throttle.hold_new = lambda active: ""
            self.engine.tools.open_lead(self.engine.store.root / "lead")  # the person has used the Principal
            workstreams.split(self.engine.store, "repo", [("DE-1", ""), ("DE-2", "DE-1")], "The design.")
            workstream_lead.switch(self.engine, CFG, "repo/DE-1", True, None)
            workstream_lead.open_session(self.engine, CFG, "repo/DE-1")
            homes = [Path(call.args[call.args.index("--cwd") + 1]) for call in asked.call_args_list if "--cwd" in call.args]
        session = homes[-1]
        settings = json.loads((session / ".claude" / "settings.local.json").read_text())
        above = [folder / name for folder in session.parents for name in ("CLAUDE.md", ".claude/CLAUDE.md", "CLAUDE.local.md") if folder.is_relative_to(self.engine.store.root) and (folder / name).is_file()]
        self.assertEqual([str(path) for path in above if not any(fnmatch(str(path), rule) for rule in settings.get("claudeMdExcludes", []))], [])


if __name__ == "__main__":
    unittest.main()
