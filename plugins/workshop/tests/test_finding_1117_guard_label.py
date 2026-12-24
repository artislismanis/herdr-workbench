"""A spaced command that the guard refuses is still told by its program and rule."""

import isolation  # noqa: F401
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_denied import exchange, write  # noqa: E402
from workshop import transcripts  # noqa: E402
from workshop.__main__ import main  # noqa: E402
from workshop.tools import denied_label  # noqa: E402

RULE = "Bash(git push --force*)"


class Label(unittest.TestCase):
    def test_a_spaced_command_the_guard_refuses_names_its_program_and_rule(self):
        folder = Path(tempfile.mkdtemp())
        flag = folder / "flag.json"
        flag.write_text(json.dumps({"permissions": {"deny": [RULE]}}))
        for command in ("git  push --force", "git push \\\n--force"):
            call = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
            with mock.patch("sys.stdin", io.StringIO(call)), mock.patch("sys.stderr", io.StringIO()) as said:
                self.assertEqual(main(["acting-guard", str(flag)]), 2, command)
            # The hook runs ahead of the deny rules, so this is what the transcript holds.
            write(folder / "s.jsonl", exchange("a", f"PreToolUse:Bash hook error: [workshop acting-guard {flag}]: {said.getvalue()}", 150))
            [(_, tool, kind)] = transcripts.denials(folder, 100, 200)
            self.assertEqual(denied_label(tool, kind, command, [RULE]), f"`git`, denied by `{RULE}`", command)


if __name__ == "__main__":
    unittest.main()
