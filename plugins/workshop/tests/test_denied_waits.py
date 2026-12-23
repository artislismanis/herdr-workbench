import isolation  # noqa: F401
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import lead, remind, transcripts  # noqa: E402
from workshop.tools import Tools  # noqa: E402
from fakes import Case  # noqa: E402
from test_denied import COMMAND, PLAIN, bash, write  # noqa: E402


class Waits(Case):
    def denied(self):
        folder = self.root / "transcripts"
        patch = mock.patch.object(transcripts, "transcripts", return_value=folder)
        patch.start()
        self.addCleanup(patch.stop)
        self.tools.denied_commands = Tools().denied_commands
        run = self.start()
        run.worktree = str(self.root)
        write(folder / "s.jsonl", bash("a", COMMAND, self.now))
        return run

    def log(self):
        return (self.engine.store.root / "events.jsonl").read_text(encoding="utf-8")

    def test_the_reminder_for_a_report_gate(self):
        run = self.denied()
        (self.engine.store.files(run) / "report.md").write_text(f"### Summary\n\nI ran `{COMMAND}`.\n", encoding="utf-8")
        self.engine._report_gate(run)
        self.assertNotIn(PLAIN, remind.asked(run))

    def test_the_event_and_reminder_for_a_sweep_question(self):
        from test_engine_planning import Sweeps  # here, so its tests aren't collected twice

        sweep = Sweeps("test_the_prompt_says_how_to_propose")
        sweep.setUp()
        sweep.tools.denials, sweep.tools.denied_text = [("a", "Bash", "bash_rule")], {"a": COMMAND}
        run = sweep.swept([{**Sweeps.CREATE, "title": f"Allow {COMMAND}"}])
        self.assertEqual(run.status, "waiting")
        self.assertNotIn(PLAIN, (sweep.engine.store.root / "events.jsonl").read_text(encoding="utf-8") + remind.asked(run))

    def test_the_event_for_what_the_lead_agent_says(self):
        run = self.denied()
        run.status, run.reason = "parked", "tasks failed: a test hung"
        self.tools.replies = [json.dumps({"retry": False, "why": f"It needs {COMMAND}"})]
        lead.look_stopped(self.engine, run, {})
        self.assertNotIn(PLAIN, self.log())


if __name__ == "__main__":
    unittest.main()
