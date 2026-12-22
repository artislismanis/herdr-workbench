import isolation  # noqa: F401
import inspect
import sys
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))

from conftest import pytest_collection_modifyitems  # noqa: E402


class LoadTestsDeselected(unittest.TestCase):
    def test_the_hook_tells_pytest_what_it_drops(self):
        class Own(unittest.TestCase):
            def test_reused(self):
                pass

            def test_own(self):
                pass

        picky = ModuleType("picky")
        picky.load_tests = lambda loader, tests, pattern: unittest.TestSuite([Own("test_own")])
        told = []
        config = SimpleNamespace(hook=SimpleNamespace(pytest_deselected=lambda items: told.extend(items)))
        session = SimpleNamespace(config=config)
        dropped, own = (SimpleNamespace(module=picky, cls=Own, name=name, config=config, session=session) for name in ("test_reused", "test_own"))
        items = [dropped, own]
        given = {"items": items, "config": config, "session": session}
        pytest_collection_modifyitems(**{name: given[name] for name in inspect.signature(pytest_collection_modifyitems).parameters})
        self.assertEqual(items, [own])
        self.assertEqual(told, [dropped])


if __name__ == "__main__":
    unittest.main()
