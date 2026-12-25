import isolation  # noqa: F401
import datetime
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import workshop.engine  # noqa: E402,F401
from workshop.boardview import timeline  # noqa: E402
from board_fakes import WIDE, run  # noqa: E402

START = 1_800_000_000
STEPS = ("tasks", "build", "ai-review", "security", "pr-text", "copilot", "ci")


def drawn(files):
    done = run("7", "finished")
    done.pipeline = {"name": "ticket", "work_item_stage": "Plan and Design", "steps": [{"id": step, "kind": "agent"} for step in STEPS]}
    done.step = len(STEPS)
    events = [{"type": "step", "step": step, "state": "running", "at": datetime.datetime.fromtimestamp(START + n * 100, datetime.timezone.utc).isoformat()} for n, step in enumerate(STEPS)]
    with tempfile.TemporaryDirectory() as folder:
        paths = []
        for name, after in files:
            path = Path(folder) / name
            path.write_text("x")
            os.utime(path, (START + after, START + after))
            paths.append(str(path))
        return [line.text for line in timeline(done, events, tuple(paths), WIDE, earlier=True)]


def under(lines, name):
    at = next(i for i, text in enumerate(lines) if text.rstrip().endswith(" " + name))
    return next(step for text in reversed(lines[:at]) for step in STEPS if f"\u25cf {step}" in text)


class Rounds(unittest.TestCase):
    def test_rounds_and_send_backs_stay_with_the_latest(self):
        lines = drawn([("departures-1.md", 150), ("departures.md", 250), ("stale-1.findings.json", 450), ("findings.json", 250)])
        self.assertEqual(under(lines, "departures-1.md"), under(lines, "departures.md"))
        self.assertEqual(under(lines, "stale-1.findings.json"), under(lines, "findings.json"))

    def test_a_file_written_for_the_next_step_sits_with_it(self):
        lines = drawn([("standards.md", 195), ("rubric.md", 295)])
        self.assertEqual("ai-review", under(lines, "standards.md"))
        self.assertEqual("security", under(lines, "rubric.md"))
