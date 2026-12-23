import isolation  # noqa: F401

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_isolation


class ImportCheck(unittest.TestCase):
    def test_every_bad_file_is_named_however_many(self):
        folder = Path(tempfile.mkdtemp())
        bad = [folder / f"test_bad_import_{number:02}.py" for number in range(40)]
        for module in bad:
            module.write_text("x = 1\n", encoding="utf-8")
        check = test_isolation.Isolation("test_every_test_module_imports_isolation_first")
        with mock.patch.object(Path, "glob", return_value=bad), self.assertRaises(AssertionError) as raised:
            check.test_every_test_module_imports_isolation_first()
        said = str(raised.exception)
        self.assertEqual([module.name for module in bad if module.name not in said], [])
