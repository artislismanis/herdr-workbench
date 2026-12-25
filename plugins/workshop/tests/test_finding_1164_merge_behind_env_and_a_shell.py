"""The Principal is refused a bare merge behind `env` and a shell: docs/reference/safety.md."""

import isolation  # noqa: F401
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_spaced_commands import LEAD_FLAG, LOCAL_SETTINGS, lead  # noqa: E402
from workshop import spacing  # noqa: E402
from workshop.tools import SHELLS  # noqa: E402

ENDS = ("", "; true", " && true", "|cat", ")", "\ntrue")


def runs(deny: list[str], command: str) -> bool:
    return not any(spacing.glob(pattern, command) for rule in deny if rule.startswith("Bash(") for pattern in spacing.patterns(rule))


class MergeBehindEnvAndAShell(unittest.TestCase):
    def test_a_merge_with_no_argument_is_refused_behind_env_and_a_shell(self):
        for tag in ("", "[ai]"):
            home = lead(False, tag)
            for file in (LEAD_FLAG, LOCAL_SETTINGS):
                deny = json.loads((home / file).read_text())["permissions"]["deny"]
                self.assertFalse(runs(deny, "env gh stack merge"))
                forms = [f"env {shell} {quote}gh stack merge{end}{quote}" for shell in SHELLS for quote in "'\"" for end in ENDS]
                self.assertEqual([form for form in forms if runs(deny, form)], [])
                for command in ("env gh pr view 5 --json mergeable", "env bash -c 'gh pr -R o/r view 5 --json mergeable'"):
                    self.assertTrue(runs(deny, command), command)


if __name__ == "__main__":
    unittest.main()
