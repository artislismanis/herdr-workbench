"""A token in the error of a hook never reaches the file of hook errors."""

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


class MaskedHookError(unittest.TestCase):
    def test_a_token_in_the_error_of_a_hook_is_not_kept(self):
        body = "def settle(engine, found):\n    raise ValueError('gh' + 'p_' + 'q' * 36)\n"
        with tempfile.TemporaryDirectory() as folder, added(bad=body), redirect_stdout(io.StringIO()):
            engine = SimpleNamespace(store=Store(Path(folder)))
            for _ in range(2):
                tick.ask_lead(engine, {}, [("", "bad", "feature", [])])
            self.assertNotIn("q" * 36, Path(folder, tick.HOOKS).read_text(encoding="utf-8"))
            self.assertEqual([line["type"] for line in engine.store.history()], ["check_failed"])


if __name__ == "__main__":
    unittest.main()
