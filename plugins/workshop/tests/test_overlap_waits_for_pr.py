import isolation  # noqa: F401
import inspect
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import launch  # noqa: E402
from workshop.engine import Engine  # noqa: E402

EXAMPLE = Path(launch.__file__).resolve().parents[1] / "config.example.toml"


class Default(unittest.TestCase):
    def test_a_shared_file_holds_until_the_pr_opens(self):
        cfg = {"repos": {"r": {}}}
        with self.subTest("run after tasks"):
            self.assertEqual(launch.overlap_waits_for(cfg)(SimpleNamespace(repo="r")), "pr")
        with self.subTest("queued work item"), mock.patch.object(launch, "holding", return_value=[]) as holding:
            launch.overlap_held(SimpleNamespace(store=None, tools=None), cfg, "r", "1", None)
            self.assertEqual(holding.call_args.args[2], "pr")
        with self.subTest("engine"):
            self.assertEqual(inspect.signature(Engine).parameters["overlap_waits_for"].default(None), "pr")
        with self.subTest("example config"):
            self.assertIn('# overlap_waits_for = "pr"', EXAMPLE.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
