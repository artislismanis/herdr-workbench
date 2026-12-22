"""The doctor checks the labels of a GitHub source listed under `sources`."""

import isolation  # noqa: F401
import unittest
from unittest import mock

from workshop.doctor import rating_labels_made


class ListedSource(unittest.TestCase):
    def test_a_listed_github_source_is_warned_about(self):
        repo = {"path": "/x", "sources": [{"provider": "github"}]}
        with mock.patch("workshop.doctor.run_json", return_value=[{"name": "size-s"}]):
            found = rating_labels_made("r", repo, {}, ())
        self.assertEqual(len(found), 1)
        self.assertIn("risk-high", found[0].note)


if __name__ == "__main__":
    unittest.main()
