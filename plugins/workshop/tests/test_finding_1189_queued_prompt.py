"""A prompt no person typed never counts as their message, even after Claude Code logs no end for an earlier queued line."""

import isolation  # noqa: F401
import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from workshop import transcripts

NOW = 1_800_000_000.0
PROMPT = "Do the hourly review"


def line(seconds_ago, kind, **more):
    return {"type": kind, "timestamp": datetime.fromtimestamp(NOW - seconds_ago, UTC).isoformat(), **more}


class QueuedPrompt(unittest.TestCase):
    def test_a_scheduled_prompt_that_was_taken_in_is_not_the_person(self):
        lines = [
            line(7200, "queue-operation", operation="enqueue", content="<task-notification>done</task-notification>"),
            line(60, "queue-operation", operation="enqueue", content=PROMPT),
            line(60, "queue-operation", operation="dequeue"),
            line(60, "user", isMeta=True, promptSource="system", message={"role": "user", "content": PROMPT}),
        ]
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "a.jsonl").write_text("".join(json.dumps(one) + "\n" for one in lines), encoding="utf-8")
            self.assertEqual(transcripts.spoke_at(Path(folder), "", replied=False), 0.0)


if __name__ == "__main__":
    unittest.main()
