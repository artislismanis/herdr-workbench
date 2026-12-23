"""After the `update` test, `workshop.features` and `sys.modules` hold the same modules."""

import isolation  # noqa: F401
import pkgutil
import sys
import unittest

import test_features
from workshop import features


class Reload(unittest.TestCase):
    def test_each_feature_attribute_is_its_module_afterwards(self):
        result = unittest.TestResult()
        test_features.Added("test_update_runs_with_a_broken_file_or_a_clash_and_loads_no_feature_file").run(result)
        self.assertTrue(result.wasSuccessful(), result.errors + result.failures)
        names = [info.name for info in pkgutil.iter_modules(features.__path__)]
        differ = [name for name in names if getattr(features, name, None) is not sys.modules.get(f"workshop.features.{name}")]
        self.assertEqual(differ, [])
