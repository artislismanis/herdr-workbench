import isolation  # noqa: F401
import json
import os
import sys
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case  # noqa: E402

from workshop import cost, transcripts, workstream_lead, workstreams  # noqa: E402

CFG = {"repos": {"repo": {"source": "github", "path": "."}}}


class OneTurn(Case):
    def test_a_turn_still_being_written_at_a_tick_is_counted_once(self):
        config = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.root / "claude")})
        config.start()
        self.addCleanup(config.stop)
        store = self.engine.store
        workstreams.split(store, "repo", [("DE-1", ""), ("DE-2", "DE-1")], "The design.")
        self.now = 500.0
        workstream_lead.switch(self.engine, CFG, "repo/DE-1", True, None)
        workstream_lead.collect(self.engine)
        folder = transcripts.transcripts(store.root / "lead" / "repo--DE-1")
        folder.mkdir(parents=True)

        def line(at):  # Claude Code writes a message's blocks as lines of their own, each with its time, the message's id and its usage
            with (folder / "s.jsonl").open("a") as out:
                out.write(json.dumps({"type": "assistant", "timestamp": datetime.fromtimestamp(at, UTC).isoformat(), "message": {"id": "m1", "model": "claude-opus-5-5", "usage": {"input_tokens": 100_000, "output_tokens": 1000}}}) + "\n")

        line(999)
        self.now = 1000.0
        workstream_lead.collect(self.engine)
        line(1002)
        for self.now in (1300.0, 9000.0):
            workstream_lead.collect(self.engine)
        spent = [e for e in store.history() if e["type"] == "spent" and e["step"] == "workstream-lead"]
        self.assertEqual(sum(e["turns"] for e in spent), 1)
        self.assertAlmostEqual(sum(e["usd"] for e in spent), cost.usd("claude-opus-5-5", {"input_tokens": 100_000, "output_tokens": 1000}), places=4)


if __name__ == "__main__":
    unittest.main()
