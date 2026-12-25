"""A dropped work item has no merged or closed PR, so a Principal question that names it holds it up."""

import isolation  # noqa: F401
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import __main__ as cli  # noqa: E402
from workshop.store import Run, Store  # noqa: E402

PIPELINE = {"name": "x", "steps": [{"id": "plan", "kind": "agent", "prompt": "tasks.md"}]}
CARD = "Ask: Start it again?\nWhy now: It was dropped.\nOption 1: Start it.\nOption 2: Leave it.\nRecommendation: 1, the work item is open.\nHolds up: r/1\n"


class DroppedWorkItem(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        config = self.tmp / "config.toml"
        config.write_text("[repos.r]\npath = '/'\n", encoding="utf-8")
        env = mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(config), "XDG_STATE_HOME": tmp.name, "CLAUDECODE": "1"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("WORKSHOP_VIA", None)
        self.store = Store(cli.state_root())

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        self.assertEqual(code, 0, err.getvalue())
        return out.getvalue()

    def test_a_named_dropped_work_item_counts(self):
        self.store.save(Run("r", "1", "/x", "main", PIPELINE, stands="finished", landed="dropped", reason="Started too early."))
        (self.tmp / "card.md").write_text(CARD, encoding="utf-8")
        self.run_main("ask", str(self.tmp / "card.md"))
        (one,) = json.loads(self.run_main("needs-you", "--json"))["decisions"]
        self.assertEqual(one["holds"], ["r/1"])


if __name__ == "__main__":
    unittest.main()
