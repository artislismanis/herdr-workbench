"""A bad `design_note` in the config never crashes `workshop update`."""
import isolation  # noqa: F401
import unittest
from pathlib import Path
from unittest import mock

from workshop import __main__ as cli


class Update(unittest.TestCase):
    def test_a_design_note_that_is_no_table_does_not_crash_update(self):
        config = Path.home() / ".config/workshop/config.toml"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text("design_note = 1\n")
        self.addCleanup(config.unlink, missing_ok=True)
        with mock.patch.object(cli, "run_update") as update:
            self.assertEqual(cli.dispatch(["update"]), 0)
        update.assert_called_once()


if __name__ == "__main__":
    unittest.main()
