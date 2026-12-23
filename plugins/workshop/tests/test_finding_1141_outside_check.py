"""A checker inside a live check is kept from the check of its own name outside, however the path is written."""

import isolation  # noqa: F401
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import livecheck, tools  # noqa: E402


class OutsideCheck(unittest.TestCase):
    def test_a_short_path_to_the_outside_check_of_the_same_name_is_refused(self):
        root = Path(tempfile.mkdtemp()).resolve()
        outer = root / "state" / "workshop"
        inner = outer / "live-checks" / "a" / "state"
        name = "repo--check-DE-1"
        own = inner / "workshop" / "runs" / name
        for folder in (own, outer / "runs" / name):
            folder.mkdir(parents=True)
        config = str(root / "config" / "config.toml")
        env = {"HOME": str(root), "XDG_STATE_HOME": str(inner), "WORKSHOP_CONFIG": config, livecheck.OUTER_CONFIG: config, livecheck.OUTER_STATE: str(outer)}
        with mock.patch.dict(os.environ, env):
            rules = tools.own_folder_rules(run_folder=tools.RunFolder(own, checker=True))
        patterns = [rule[len("Bash("):-1] for rule in rules if rule.startswith("Bash(")]
        for home in ("~", "$HOME"):
            spelled = f"{home}/state/workshop/runs/{name}"
            for command in (f"echo x > {spelled}/check.md", f"rm -rf {spelled}", f"mv {spelled} /tmp/x"):
                self.assertTrue(any(tools._glob(pattern, command) for pattern in patterns), command)


if __name__ == "__main__":
    unittest.main()
