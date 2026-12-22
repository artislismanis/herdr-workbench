import isolation  # noqa: F401
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.features import digest  # noqa: E402
from workshop.store import Store  # noqa: E402


class BadExport(unittest.TestCase):
    def week_with(self, body):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        engine = mock.Mock()
        engine.store = Store(Path(tmp.name))
        engine.clock.return_value = 10 * digest.EVERY
        shares = Path(tmp.name) / "shares"
        shares.mkdir()
        (shares / "stats-share-2026-12-01.json").write_text(body, encoding="utf-8")
        return digest.consult(engine, mock.ANY)

    def test_a_list_for_an_export_is_ignored_not_raised(self):
        self.assertEqual(self.week_with("[]")["findings"], [])

    def test_a_shadow_row_that_is_no_row_is_ignored_not_raised(self):
        self.assertEqual(self.week_with('{"shadow": [1]}')["findings"], [])

    def test_a_shadow_row_missing_a_field_is_ignored_not_raised(self):
        self.assertEqual(self.week_with('{"shadow": [{"source": "t", "judged": 9, "agreement": 0.1}]}')["findings"], [])


if __name__ == "__main__":
    unittest.main()
