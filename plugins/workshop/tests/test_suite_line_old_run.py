import isolation  # noqa: F401
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine import Engine  # noqa: E402
from workshop.store import Store  # noqa: E402
from fakes import FakeSource, FakeThrottle, FakeTools  # noqa: E402


class OldRun(unittest.TestCase):
    def test_a_qa_started_before_the_line_still_has_a_time_limit(self):
        root = Path(tempfile.mkdtemp())
        tools, source, now = FakeTools(root), FakeSource(), [1000.0]
        engine = Engine(tools, Store(root / "state"), lambda run: source, FakeThrottle(), clock=lambda: now[0])
        steps = {"name": "x", "steps": [{"id": "work", "kind": "agent", "prompt": "implement.md"}, {"id": "qa", "kind": "command", "verdict": ["PASS", "FAILED"], "minutes": 5}, {"id": "after", "kind": "gate", "report": "qa"}]}
        run = engine.start("r", "1", root, "main", steps, source, commands={"qa": "x"})
        # As saved by a workshop with no line: qa is running and no qa.line was ever written.
        run.step, run.phase, run.command_pid, run.started_at = 1, "prompted", 4242, now[0]
        now[0] += 301
        engine.advance(run)
        self.assertEqual(tools.stopped, [4242])


if __name__ == "__main__":
    unittest.main()
