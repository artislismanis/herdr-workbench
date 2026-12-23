"""Each prompt that sends work to a builder gives it the same limit on tests."""

import isolation  # noqa: F401
import tempfile
import unittest
from pathlib import Path

from fakes import FakeSource, FakeThrottle, FakeTools
from workshop.engine import Engine
from workshop.engine_base import OWN_TESTS
from workshop.pipeline import load
from workshop.store import Store

COMMANDS = {"qa": "lint", "touched": {"tests/test_*.py": "python3 -m pytest -n 4 {files}"}}


class SendBack(unittest.TestCase):
    def test_every_send_back_to_the_builder_has_the_limit_and_the_commands(self):
        root = Path(tempfile.mkdtemp())
        source = FakeSource()
        engine = Engine(FakeTools(root), Store(root / "state"), lambda run: source, FakeThrottle(), clock=lambda: 1000.0)
        for prompt, sender in (("fix-finding-test.md", "qa"), ("fix-ci.md", "ci"), ("fix-copilot.md", ""), ("fix-commit.md", ""), ("rework.md", "")):
            with self.subTest(prompt=prompt):
                run = engine.start("r", "1", root, "main", load("ticket"), source, commands=COMMANDS, restart=True)
                run.step, run.phase = run.index_of("implement"), ""
                run.next_prompt, run.sent_back = prompt, sender
                run = engine.advance(run)
                sent = max(engine.store.files(run).glob("prompt-implement-*.md"), key=lambda path: path.stat().st_mtime_ns).read_text(encoding="utf-8")
                self.assertIn(OWN_TESTS, sent)
                self.assertIn("`python3 -m pytest -n 4 {files}`", sent)


if __name__ == "__main__":
    unittest.main()
