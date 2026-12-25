import isolation  # noqa: F401
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case  # noqa: E402
from test_learn import a_run  # noqa: E402
from workshop import learn  # noqa: E402

TOKEN = "ghp_" + "a1B2" * 9  # in parts, so no scanner reads it as real


class NoTranscript(Case):
    def test_a_sweep_hides_a_token_from_a_run_with_no_transcript(self):
        run = self.start()
        (self.engine.store.files(run) / "ai-review.md").write_text(f"Run `curl -H {TOKEN}`\n\nVERDICT: CHANGES_NEEDED\n", encoding="utf-8")
        self.engine.save(run)
        self.tools.denied_commands = lambda work: {}  # Claude Code deleted the transcript
        sweep = a_run(self.engine.store, self.root, "sweep-learn-2", repo=run.repo, sweeping="learn")
        learn.gather(self.engine.store, sweep, time.time(), self.engine._cleaner, self.engine.tools.escape)
        copy = next(self.engine.store.files(sweep).rglob("ai-review.md")).read_text(encoding="utf-8")
        self.assertNotIn(TOKEN, copy)

    def test_a_work_item_write_hides_a_token_with_nothing_denied(self):
        run = self.start()
        self.engine._send(run, "comment", f"Run `curl -H {TOKEN}`")
        self.assertNotIn(TOKEN, self.source.sent[-1])


if __name__ == "__main__":
    unittest.main()
