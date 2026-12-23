"""A single `&`, brackets or extra spaces hide no acting command from the guard."""

import isolation  # noqa: F401
import io
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from workshop.session_token import guard_main


def guard(command: str, grant: tuple[str, ...] = ()) -> int:
    root = Path(tempfile.mkdtemp())
    sessions = root / "agent-settings" / "sessions"
    sessions.mkdir(parents=True)
    (sessions / "builder-1.guard").write_text(json.dumps({"role": "run", "grant": grant}))
    stdin = json.dumps({"session_id": "builder-1", "tool_name": "Bash", "tool_input": {"command": command}})
    with mock.patch("sys.stdin", io.StringIO(stdin)), mock.patch("sys.stderr", io.StringIO()):
        return guard_main(root)


class Hidden(unittest.TestCase):
    def check(self, code: int, *commands: str):
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(guard(command), code)

    def test_a_single_ampersand_starts_a_new_command(self):
        self.check(2, "true & workshop approve r/5", "true&workshop approve r/5", "true |& workshop approve r/5", "workshop approve r/5&")

    def test_extra_spaces_and_tabs_hide_nothing(self):
        self.check(2, "workshop  approve r/5", "workshop\tapprove r/5", "workshop approve  r/5", "uv  run  workshop  approve r/5", "uv\trun\tworkshop\tapprove\tr/5")

    def test_a_subshell_hides_nothing(self):
        self.check(2, "$(workshop approve r/5)", 'echo "$(workshop approve r/5)"', "(workshop approve r/5)")

    def test_a_command_that_types_into_a_pane_is_refused_in_each_form(self):
        self.check(2, "true & herdr pane run 1-2 x", "herdr  pane  run 1-2 x", "herdr\tpane\trun 1-2 x", "(herdr pane run 1-2 x)", "$(herdr pane run 1-2 x)")

    def test_what_reads_still_runs(self):
        self.check(0, "workshop status", "workshop  status", "workshop status 2>&1", "workshop status &>out", "workshop status &", "(workshop status)", "$(workshop status)", 'grep -rn "workshop approve" .', 'git commit -m "Deny workshop approve to run agents"')

    def test_a_quoted_split_character_after_an_assignment_stays_refused(self):
        self.check(2, 'A="x&y" workshop approve r/5', 'A="(x)y" workshop approve r/5')

    def test_a_grant_lifts_only_its_own_command(self):
        self.assertEqual(guard("true & workshop start r 5", ("start",)), 0)
        self.assertEqual(guard("true & workshop approve r/5", ("start",)), 2)

    def test_a_long_line_is_judged_quickly(self):
        lines = ("& " * 5000, "(" * 5000, " " * 100000, "".join(f"echo {n} & " for n in range(5000)))
        for number, line in enumerate(lines):
            with self.subTest(line=number):
                start = time.monotonic()
                self.assertEqual(guard(f"{line}workshop status"), 0)
                self.assertEqual(guard(f"{line}& workshop approve r/5"), 2)
                self.assertLess(time.monotonic() - start, 5)


if __name__ == "__main__":
    unittest.main()
