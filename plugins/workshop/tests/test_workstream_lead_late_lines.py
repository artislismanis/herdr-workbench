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

from workshop import transcripts, workstream_lead, workstreams  # noqa: E402

CFG = {"repos": {"repo": {"source": "github", "path": "."}}}


class LateLines(Case):
    def test_a_turn_stamped_before_a_tick_and_written_after_it_is_counted_once(self):
        """Claude Code stamps each line as its block ends and writes a message's lines seconds later, so a tick can fall between a line's time and its arrival."""
        config = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.root / "claude")})
        config.start()
        self.addCleanup(config.stop)
        store = self.engine.store
        workstreams.split(store, "repo", [("DE-1", ""), ("DE-2", "DE-1")], "The design.")
        self.now = 500.0
        workstream_lead.switch(self.engine, CFG, "repo/DE-1", True, None)
        folder = transcripts.transcripts(store.root / "lead" / "repo--DE-1")
        folder.mkdir(parents=True)

        def lines(message, *times):
            with (folder / "s.jsonl").open("a") as out:
                for at in times:
                    out.write(json.dumps({"type": "assistant", "timestamp": datetime.fromtimestamp(at, UTC).isoformat(), "message": {"id": message, "model": "claude-opus-5-5", "usage": {"input_tokens": 100_000, "output_tokens": 1000}}}) + "\n")

        def turns():
            return sum(e["turns"] for e in store.history() if e["type"] == "spent" and e["step"] == "workstream-lead")

        self.now = 1000.0
        workstream_lead.collect(self.engine)  # the first message is under way, and none of it is in the file yet
        lines("m1", 999, 1002)
        for self.now in (1300.0, 1600.0):
            workstream_lead.collect(self.engine)
        with self.subTest("its lines fall either side of the tick"):
            self.assertEqual(turns(), 1)
        before = turns()
        lines("m2", 1599)  # all of it stamped before the last tick
        for self.now in (1900.0, 9000.0):
            workstream_lead.collect(self.engine)
        with self.subTest("its only line is from before the tick"):
            self.assertEqual(turns() - before, 1)


if __name__ == "__main__":
    unittest.main()
