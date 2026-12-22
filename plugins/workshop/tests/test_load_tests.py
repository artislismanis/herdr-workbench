import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))

from conftest import pytest_collection_modifyitems  # noqa: E402


class LoadTests(unittest.TestCase):
    def test_pytest_runs_only_what_load_tests_picks(self):
        class Base(unittest.TestCase):
            def test_reused(self):
                pass

        class Own(Base):
            def test_own(self):
                pass

        def item(module, cls, name):
            return SimpleNamespace(module=module, cls=cls, name=name)

        picky, plain = ModuleType("picky"), ModuleType("plain")
        picky.load_tests = lambda loader, tests, pattern: unittest.TestSuite([unittest.TestSuite([Own("test_own")])])
        own, other = item(picky, Own, "test_own"), item(plain, Own, "test_reused")
        items = [item(picky, Base, "test_reused"), item(picky, Own, "test_reused"), own, other]
        config = SimpleNamespace(hook=SimpleNamespace(pytest_deselected=lambda items: None))
        pytest_collection_modifyitems(config, items)
        self.assertEqual(items, [own, other])


if __name__ == "__main__":
    unittest.main()
