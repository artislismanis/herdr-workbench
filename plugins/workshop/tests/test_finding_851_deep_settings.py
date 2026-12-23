"""A diff that makes the settings file too deep to read never takes the tick down."""

import isolation  # noqa: F401
import unittest

from test_protected_edit import SETTINGS, Edits, diff, edit
from workshop.__main__ import advance_all


class DeepSettings(Edits):
    def test_the_tick_goes_on(self):
        (self.kept() / "protected-edit.md").write_text(edit(diff(SETTINGS, "{}", "[" * 200_000), SETTINGS))
        self.tools.statuses[self.run_.agent] = "idle"
        try:
            advance_all(self.engine)
        except RecursionError:
            self.fail("the settings in one diff stopped the tick for every run")
        self.assertEqual(self.text(), "{}\n")


if __name__ == "__main__":
    unittest.main()
