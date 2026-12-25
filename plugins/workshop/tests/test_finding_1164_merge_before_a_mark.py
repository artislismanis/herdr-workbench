"""The Principal is refused a merge behind a shell whatever ends the command: docs/reference/safety.md."""

import isolation  # noqa: F401
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_spaced_commands import LEAD_FLAG, lead  # noqa: E402
from workshop import spacing  # noqa: E402
from workshop.tools import SHELLS  # noqa: E402

ENDS = ("; true", ";true", "&& true", "|| true", "| cat", "&", ")", ">log")


def runs(deny: list[str], command: str) -> bool:
    return not any(spacing.glob(pattern, command) for rule in deny if rule.startswith("Bash(") for pattern in spacing.patterns(rule))


class MergeBeforeAMark(unittest.TestCase):
    def test_a_merge_with_no_argument_is_refused_before_any_mark_that_ends_it(self):
        for tag in ("", "[ai]"):
            deny = json.loads((lead(False, tag) / LEAD_FLAG).read_text())["permissions"]["deny"]
            self.assertFalse(runs(deny, "gh stack merge"))
            forms = [f"{shell} 'gh stack merge{end}'" for shell in SHELLS for end in (*ENDS, "\ntrue")]
            self.assertEqual([form for form in forms if runs(deny, form)], [])
            self.assertTrue(runs(deny, "bash -c 'gh pr -R o/r view 5 --json mergeable'"))


if __name__ == "__main__":
    unittest.main()
