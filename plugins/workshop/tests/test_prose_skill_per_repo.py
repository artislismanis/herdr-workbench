import isolation  # noqa: F401
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine import Engine  # noqa: E402
from workshop.pipeline import PROSE_SKILLS, load  # noqa: E402
from workshop.store import Store  # noqa: E402
from fakes import FakeSource, FakeThrottle, FakeTools  # noqa: E402


class StepPromptUsesTheRepoProseSkill(unittest.TestCase):
    def test_the_card_rules_ending_a_step_prompt_name_the_repos_skill(self):
        root = Path(tempfile.mkdtemp())
        tools, source = FakeTools(root), FakeSource()
        engine = Engine(tools, Store(root / "state"), lambda run: source, FakeThrottle(), clock=lambda: 1000.0)
        with mock.patch.dict(PROSE_SKILLS, {"": "top:x", "r": "repo:y"}):
            run = engine.start("r", "7", root, "main", load("gated"), source)
            engine.advance(run)
        sent = " ".join(p[1] for p in tools.prompts)
        self.assertIn("`repo:y`", sent)
        self.assertNotIn("`top:x`", sent)
