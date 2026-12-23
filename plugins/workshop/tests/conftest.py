import sys
import unittest


def cases(suite):
    return [case for test in suite for case in (cases(test) if isinstance(test, unittest.TestSuite) else [test])]


def pytest_runtest_teardown(item):
    """Clears the meter, so one test never counts for the next."""
    if shell := sys.modules.get("workshop.shell"):
        shell.METER, shell.CALLER = None, "command"


def pytest_collection_modifyitems(config, items):
    """Keeps only the tests a module picks in `load_tests`, as `unittest` does."""
    picked = {}
    for module in {item.module for item in items if hasattr(item.module, "load_tests")}:
        suite = module.load_tests(unittest.defaultTestLoader, None, None)
        picked[module] = {(type(case), case._testMethodName) for case in cases(suite)}
    kept, dropped = [], []
    for item in items:
        (kept if item.module not in picked or (item.cls, item.name) in picked[item.module] else dropped).append(item)
    items[:] = kept
    config.hook.pytest_deselected(items=dropped)
