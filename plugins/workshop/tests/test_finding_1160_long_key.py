import isolation  # noqa: F401
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.boardview import backlog, columns  # noqa: E402
from workshop.sources import MarkdownSource  # noqa: E402


class LongKey(unittest.TestCase):
    def test_a_long_key_leaves_the_size_and_risk_on_screen(self):
        source = MarkdownSource(Path(tempfile.mkdtemp()))
        key = source.create("Retry the nightly load when the warehouse is briefly unavailable", "body")
        items = [
            {"key": key, "title": source.get(key).title, "url": "", "column": "queued", "size": "M", "risk": "medium"},
            {"key": "x", "title": "A short title", "url": "", "column": "new", "size": "S", "risk": "low"},
        ]
        snapshot = {"repos": {"app": {"error": "", "items": items}}}
        for screen in (80, 56):
            with self.subTest(screen=screen):
                lines = backlog(snapshot, {}, lambda repo, key: False, screen - 1)
                rows = ["".join(span.text for span in line.spans) for line in lines]
                long, short = [row for row in rows if "app/" in row]
                for row in (long, short):
                    self.assertLess(columns(row), screen)
                self.assertRegex(long, r"^ 1  app/retry.*M  medium$")
                self.assertRegex(short, r"app/x .*A sho.*S  low *$")


if __name__ == "__main__":
    unittest.main()
