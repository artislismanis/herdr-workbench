import isolation  # noqa: F401
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop import scoring  # noqa: E402
from workshop.launch import risk_for  # noqa: E402
from workshop.pipeline import expand, validate  # noqa: E402
from workshop.sources import PrepareSource  # noqa: E402
from workshop.tools import ToolError  # noqa: E402
from fakes import Case  # noqa: E402


class RunsWhoseKeyIsNoTicket(Case):
    """A trial prompt must not stop a planning or sweep run, as neither key names a ticket."""

    def setUp(self):
        super().setUp()
        none = str(self.root / "none")
        env = mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": none, "WORKSHOP_REPOS": none, "WORKSHOP_PROMPTS": none})
        env.start()
        self.addCleanup(env.stop)

        def labels(key):
            if key != "DE-1":
                raise ToolError(f"no ticket {key}")
            return []

        source = PrepareSource(SimpleNamespace(labels=labels), {})
        read = mock.patch("workshop.launch.prepare_source", return_value=source)
        read.start()
        self.addCleanup(read.stop)
        self.engine.risk_for = risk_for({"repos": {"repo": {}}})

    def test_each_gets_the_prompt_of_the_step(self):
        for key, more in (("sweep-docs-20261223", {"sweeping": "docs"}), ("prep-DE-1", {"preparing": True})):
            with self.subTest(key=key):
                self.setUp()
                pipeline = validate(expand({"steps": ["implement"], "step": {"implement": {"trial": {"prompt": "ai-review-light.md", "share": 50}}}}, "mine"))
                with mock.patch.object(scoring.RNG, "random", return_value=0.1):
                    run = self.engine.start("repo", key, self.root, "main", pipeline, self.source, **more)
                self.assertNotEqual(run.status, "parked", run.reason)
                self.assertTrue((self.engine.store.files(run) / "prompt-implement-1.md").exists())


if __name__ == "__main__":
    unittest.main()
