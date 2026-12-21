import isolation  # noqa: F401
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import livecheck  # noqa: E402
from workshop.store import Store  # noqa: E402
from workshop.tools import own_folder_rules  # noqa: E402


def denied(rules: list[str], path: Path) -> bool:
    """True where a `Edit(//folder/**)` rule takes in the path."""
    for rule in rules:
        if rule.startswith("Edit(/") and rule.endswith("/**)"):
            if str(path).startswith(rule[len("Edit(/"):-len("/**)")] + "/"):
                return True
    return False


class InnerRunFolders(unittest.TestCase):
    def test_agents_inside_a_check_can_still_write_the_run_folders_of_the_check(self):
        base = Path(os.path.abspath(tempfile.mkdtemp()))
        home = base / "home"
        config, state = home / ".config" / "workshop" / "config.toml", home / ".local" / "state" / "workshop"
        with mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(config), "XDG_STATE_HOME": str(home / ".local" / "state"), "HOME": str(home)}):
            where = livecheck.folder(Store(state), "r", "7")
            outside = livecheck.env_of(where)
        with mock.patch.dict(os.environ, {**outside, "HOME": str(home)}):
            rules = own_folder_rules()
        run_folder = livecheck.inner(where).root / "runs" / "s--1"
        self.assertFalse(denied(rules, run_folder / "implement.md"), "a deny on the outer live-checks folder takes in the runs inside")
        self.assertTrue(denied(rules, where / "check.json") or f"Edit(/{where}/check.json)" in rules, "check.json must stay denied")


if __name__ == "__main__":
    unittest.main()
