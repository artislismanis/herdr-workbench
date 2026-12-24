import isolation  # noqa: F401
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.features import odd_cases, versions  # noqa: E402
from workshop.pipeline import expand, validate  # noqa: E402


class ListInTheVersion(unittest.TestCase):
    def test_an_edit_to_the_list_of_odd_cases_changes_the_version(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        patch = mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(root / "yours/config.toml"), "XDG_STATE_HOME": folder.name, **{f"WORKSHOP_{name}": str(root / "yours" / name.lower()) for name in ("PROMPTS", "PIPELINES", "REPOS")}})
        patch.start()
        self.addCleanup(patch.stop)
        pipeline = validate(expand({"steps": ["tasks", "implement"], "step": {}}, "x"))
        real = versions.contract_text
        edited = lambda name, repo="": real(name, repo) + ("\nMore." if name == "odd-cases.md" else "")  # noqa: E731
        before = versions.digest(pipeline, "M-low", {}, root, "r")
        small = versions.digest(pipeline, "S-low", {}, root, "r")
        with mock.patch.object(versions, "contract_text", edited), mock.patch.object(odd_cases, "contract_text", edited):
            self.assertNotEqual(versions.digest(pipeline, "M-low", {}, root, "r"), before)
            self.assertEqual(versions.digest(pipeline, "S-low", {}, root, "r"), small)
