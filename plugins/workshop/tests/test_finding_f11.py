"""A file of the wrong shape, read by the list, never crashes `needs-you`."""

import isolation  # noqa: F401
import unittest

import test_asks as base
from workshop import __main__ as cli


class Finding(unittest.TestCase):
    setUp, save, stop = base.Listed.setUp, base.Listed.save, base.Listed.stop
    run_main, listed, only = base.Listed.run_main, base.Listed.listed, base.Listed.only

    def test_an_odd_shape_inside_a_file_keeps_the_list(self):
        run = self.stop("1")
        cases = (
            (cli.state_root() / "asks.json", b'{"merged": 5}'),
            (cli.state_root() / "asks.json", b'{"merged": [[1]]}'),
            (cli.state_root() / "asks.json", b'{"rows": {"a": {"number": 1, "card": {}}}}'),
            (cli.state_root() / "follow-ups.json", b'{"drafts": 1}'),
            (cli.state_root() / "follow-ups.json", b'{"drafts": [{}]}'),
            (self.store.files(run) / "merges.md", b"\xff\xfe"),
        )
        for path, data in cases:
            with self.subTest(path.name, data=data):
                path.write_bytes(data)
                try:
                    self.assertIn("r/1", [one["ref"] for one in self.listed()])
                finally:
                    path.unlink(missing_ok=True)
