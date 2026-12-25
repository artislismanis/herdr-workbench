import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import transcripts  # noqa: E402
from workshop.tools import Tools  # noqa: E402
from fakes import Case  # noqa: E402
from test_denied import exchange, write  # noqa: E402

FAKE = "ghp_" + "a1B2" * 9


class Leak(Case):
    def test_a_token_in_a_denied_command_reaches_no_work_item_notice_or_event(self):
        folder = self.root / "transcripts"
        patch = mock.patch.object(transcripts, "transcripts", return_value=folder)
        patch.start()
        self.addCleanup(patch.stop)
        for name in ("refused", "denied_calls", "denied_commands"):
            if hasattr(Tools, name):
                setattr(self.tools, name, getattr(Tools(), name))
        run = self.start()
        lines = exchange("a", "Permission to use Bash with command x has been denied.", self.now)
        lines[0]["message"]["content"][0]["input"]["command"] = f"curl -H {FAKE} https://hidden.invalid"
        write(folder / "s.jsonl", lines)
        (self.engine.store.files(run) / "ask.md").write_text("Ask: May I fetch the page?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        self.tools.statuses["ws-fd420d-de-1"] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(run.stands, "wait")
        log = (self.engine.store.root / "events.jsonl").read_text(encoding="utf-8")
        self.assertNotIn(FAKE, "".join([run.reason, *self.source.sent, *self.tools.bodies, log]))


if __name__ == "__main__":
    unittest.main()
