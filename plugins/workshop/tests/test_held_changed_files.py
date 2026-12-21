import isolation  # noqa: F401
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import lead  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.store import Store  # noqa: E402
from fakes import FakeSource, FakeThrottle, FakeTools  # noqa: E402


class QaChangedFiles(unittest.TestCase):
    def test_a_rule_with_a_reason_word_still_leaves_changed_files_to_you(self):
        root = Path(tempfile.mkdtemp())
        tools, source = FakeTools(root), FakeSource()
        engine = Engine(tools, Store(root / "state"), lambda run: source, FakeThrottle(), clock=lambda: 1000.0)
        steps = {"name": "x", "steps": [{"id": "work", "kind": "agent", "prompt": "implement.md"}, {"id": "qa", "kind": "command", "verdict": ["PASS", "FAILED"], "then": {"FAILED": {"park": "qa failed.", "reason": "other"}}}]}
        tools.touched_files = ["uv.lock"]
        run = engine.start("r", "1", root, "main", steps, source, commands={"qa": "x"})
        run.step, run.phase = 1, ""
        run = engine.advance(run)
        (engine.store.files(run) / "qa.exit").write_text("0\n", encoding="utf-8")
        run = engine.advance(run)
        self.assertIn("changed files, which would land in the PR", run.detail)
        self.assertEqual(lead.stopped(run), "")
