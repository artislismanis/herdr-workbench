"""The builder of a rework from a reply run gets the same limit on tests as any other build."""

import isolation  # noqa: F401
import tempfile
import unittest
from pathlib import Path

from fakes import FakeSource, FakeThrottle, FakeTools
from workshop.engine import Engine
from workshop.engine_base import OWN_TESTS
from workshop.pipeline import load
from workshop.store import Store


class ReplyRework(unittest.TestCase):
    def test_the_rework_build_has_the_limit(self):
        root = Path(tempfile.mkdtemp())
        source = FakeSource()
        engine = Engine(FakeTools(root), Store(root / "state"), lambda run: source, FakeThrottle(), clock=lambda: 1000.0)
        run = engine.start("r", "1", root, "main", load("reply"), source, commands={"qa": "lint"}, restart=True)
        run.step, run.phase = run.index_of("implement"), ""
        run = engine.advance(run)
        sent = next(engine.store.files(run).glob("prompt-implement-*.md")).read_text(encoding="utf-8")
        self.assertIn(OWN_TESTS, sent)


if __name__ == "__main__":
    unittest.main()
