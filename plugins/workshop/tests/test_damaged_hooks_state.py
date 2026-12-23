"""A damaged file of hook errors never ends the tick."""

import isolation  # noqa: F401
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

from test_features import added
from workshop import tick
from workshop.store import Store


class DamagedHooks(unittest.TestCase):
    def test_a_damaged_file_of_hook_errors_does_not_end_the_tick(self):
        for text in ("", "{", "[]"):
            with self.subTest(text), tempfile.TemporaryDirectory() as folder:
                engine = SimpleNamespace(store=Store(Path(folder)))
                Path(folder, tick.HOOKS).write_text(text, encoding="utf-8")
                settled = []
                with added(good="def settle(engine, found):\n    found.append('settled')\n"), redirect_stdout(io.StringIO()):
                    tick.ask_lead(engine, {}, [("", "good", "feature", settled)])
                self.assertEqual(settled, ["settled"])


if __name__ == "__main__":
    unittest.main()
