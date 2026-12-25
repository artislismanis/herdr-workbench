import isolation  # noqa: F401
import datetime
import os
import tempfile
import unittest
from pathlib import Path

import workshop.engine  # noqa: F401
from board_fakes import WIDE, run
from workshop.boardview import timeline

START = 1_800_000_000
STEPS = ("write-work-item", "light-1", "queue")
FILES = (("draft.md", 50), ("annotations.md", 50), ("talk-settings.json", 50), ("light-1-draft.md", 150))


class Talks(unittest.TestCase):
    def test_files_of_a_planning_run_have_a_home(self):
        done = run("7", "finished")
        done.pipeline = {"name": "prepare-draft", "steps": [{"id": step, "kind": "agent"} for step in STEPS]}
        done.step = len(STEPS)
        events = [{"type": "step", "step": step, "state": "running", "at": datetime.datetime.fromtimestamp(START + n * 100, datetime.timezone.utc).isoformat()} for n, step in enumerate(STEPS)]
        with tempfile.TemporaryDirectory() as folder:
            paths = []
            for name, after in FILES:
                path = Path(folder) / name
                path.write_text("x")
                os.utime(path, (START + after, START + after))
                paths.append(str(path))
            lines = [line.text for line in timeline(done, events, tuple(paths), WIDE, earlier=True)]
        first = next(i for i, text in enumerate(lines) if "\u25cf write-wor" in text)
        last = next((i for i, text in enumerate(lines) if text.strip() == "Other"), len(lines))
        self.assertEqual([], [name for name, _ in FILES if not any(text.rstrip().endswith(" " + name) for text in lines[first:last])])
