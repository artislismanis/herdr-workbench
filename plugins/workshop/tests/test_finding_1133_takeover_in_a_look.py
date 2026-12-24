"""A wait that starts while an older one looks keeps the record, and the older one ends."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_lead_wait import Wait, lead_wait  # noqa: E402


class TakeoverInALook(Wait):
    def test_the_older_wait_ends_and_leaves_the_record_to_the_newer(self):
        def a_newer_wait_starts(engine, cfg, name):
            self.store.write("wait-lead.json", self.store.read("wait-lead.json") | {"pid": 1, "began": "newer"})
            return iter([])

        self.ends(minutes=1)  # only the older wait, still running, would ever print this
        with mock.patch.object(lead_wait, "looked", a_newer_wait_starts):
            said = self.wait()
        self.assertIn("taken over", said)
        self.assertEqual(self.store.read("wait-lead.json")["pid"], 1)


if __name__ == "__main__":
    unittest.main()
