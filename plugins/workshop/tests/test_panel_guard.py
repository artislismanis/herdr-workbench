"""An extra reviewer of the panel is held to the acting guard, as every run agent is."""

import isolation  # noqa: F401
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import session_token  # noqa: E402
from workshop.pipeline import state_root  # noqa: E402
from workshop.tools import Launch, Tools  # noqa: E402


class ExtraReviewer(unittest.TestCase):
    def test_a_command_that_acts_for_the_person_is_refused(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        bin_, folder = root / "bin", root / "folder"
        bin_.mkdir()
        (folder / "checkout").mkdir(parents=True)
        (folder / "prompt.md").write_text("read this", encoding="utf-8")
        (bin_ / "claude").write_text('#!/bin/sh\nprintf "%s\\n" "$@" > ../argv\n', encoding="utf-8")
        (bin_ / "claude").chmod(0o755)
        with mock.patch.dict(os.environ, {"PATH": f"{bin_}:{os.environ['PATH']}"}):
            pid = Tools().start_reviewer(folder, folder / "checkout", "sonnet", "", "main", [], Launch([], {"env": {}}), 60, [])
            os.waitpid(pid, 0)
        argv = (folder / "argv").read_text(encoding="utf-8").split("\n")
        self.assertIn("--session-id", argv, "workshop keeps no record of this session, so its guard reads it as yours")
        event = {"session_id": argv[argv.index("--session-id") + 1], "tool_name": "Bash", "tool_input": {"command": "workshop approve DE-1"}, "cwd": str(folder / "checkout")}
        self.assertTrue(session_token.acting_guard(state_root(), json.dumps(event), {}))


if __name__ == "__main__":
    unittest.main()
