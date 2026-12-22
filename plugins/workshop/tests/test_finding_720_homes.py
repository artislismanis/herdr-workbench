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
STEPS = ("tasks", "implement", "ai-review", "security", "pr-text", "copilot", "ci")


def drawn(files):
    done = run("7", "done")
    done.pipeline = {"name": "ticket", "ticket_stage": "Plan and Design", "steps": [{"id": step, "kind": "agent"} for step in STEPS]}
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


class Homes(unittest.TestCase):
    def test_files_of_a_delivery_run_have_a_home(self):
        names = ("checked.json", "premise.md", "premise-fix-ci-1.md", "held-implement.md", "glossary.md", "published.md", "places.md", "links.json", "parts.json", "handoffs.json", "settings.local.changed.json", "copilot-replies.json", "pr-body.md", "fix-pr.json", "finding-tests.json", "rounds.md", "rounds-earlier.md", "rounds.json", "follow-up.md")
        lines = drawn([(name, 150) for name in names])
        at = next((i for i, text in enumerate(lines) if text.strip() == "Other"), len(lines))
        self.assertEqual([], [name for name in names if any(name in text for text in lines[at:])])
