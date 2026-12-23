"""A saved answer of GitHub with the wrong shape is read in full again, so it can't end a tick."""

import isolation  # noqa: F401
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workshop.shell import Unchanged
from workshop.sources import GitHubSource

LISTED = [{"number": 2, "title": "T", "html_url": "u", "labels": [{"name": "ai"}]}]


def gh(*argv, **_):
    if any(part.startswith("If-None-Match") for part in argv):
        raise Unchanged("gh: HTTP 304")
    return f'HTTP/2.0 200 OK\nEtag: W/"1"\n\n{json.dumps(LISTED)}'


class SavedShape(unittest.TestCase):
    def test_a_saved_answer_of_the_wrong_shape_is_read_in_full(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        source = GitHubSource(root, "ai")
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(root)}), mock.patch("workshop.etags.run", gh):
            self.assertEqual(source.ready(), ["2"])
            (saved,) = (root / "workshop" / "etags").iterdir()
            for answer in (None, [None]):
                with self.subTest(answer=answer):
                    saved.write_text(json.dumps({"etag": 'W/"1"', "answer": answer}), encoding="utf-8")
                    self.assertEqual(source.ready(), ["2"])


if __name__ == "__main__":
    unittest.main()
