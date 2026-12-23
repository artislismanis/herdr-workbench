"""How `design_note` in the config is read by `workshop` commands."""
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

    def test_the_rounds_setting_reaches_the_engine(self):
        config = Path.home() / ".config/workshop/config.toml"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text("[design_note]\nrounds = 3\n")
        self.addCleanup(config.unlink, missing_ok=True)
        with mock.patch.object(cli, "Engine", side_effect=SystemExit) as engine, self.assertRaises(SystemExit):
            cli.dispatch(["status"])
        self.assertEqual(engine.call_args.kwargs["note_rounds"], 3)


if __name__ == "__main__":
    unittest.main()
