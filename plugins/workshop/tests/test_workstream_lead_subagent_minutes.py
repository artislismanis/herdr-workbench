import isolation  # noqa: F401
import json
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import cost, transcripts  # noqa: E402


class SubagentMinutes(unittest.TestCase):
    def test_a_round_of_subagent_turns_counts_its_time(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        work = Path(folder.name)
        logs = transcripts.transcripts(work)
        for path, ident, at in ((logs / "s.jsonl", "m1", 100), (logs / "s" / "subagents" / "agent-1.jsonl", "a1", 110), (logs / "s" / "subagents" / "agent-1.jsonl", "a2", 710)):
            path.parent.mkdir(parents=True, exist_ok=True)
            message = {"id": ident, "model": "claude-opus-5-5", "usage": {"input_tokens": 10}}
            with path.open("a") as out:
                out.write(json.dumps({"type": "assistant", "timestamp": datetime.fromtimestamp(at, UTC).isoformat(), "message": message}) + "\n")
        found = cost.spent(work, 0, 1000, skip={"m1"})
        self.assertEqual((found["turns"], found["minutes"]), (2, 10.0))


if __name__ == "__main__":
    unittest.main()
