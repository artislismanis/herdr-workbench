"""A session file that can't be read, or that names no folder, lets no gate through from the folder of the Lead tab: features/without_me.md."""

import isolation  # noqa: F401
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_lead_box  # noqa: E402
from workshop import acting  # noqa: E402

SESSIONS = acting._sessions  # the box tests replace it


class UnreadSession(unittest.TestCase):
    def test_a_gate_waits_for_the_click_where_the_session_file_cant_be_read(self):
        box = test_lead_box.Gates()
        self.addCleanup(box.doCleanups)
        box.setUp()
        box.gate()
        home = box.store.root / "lead"
        home.mkdir(parents=True)
        file = Path.home() / ".claude" / "sessions" / f"{os.getppid()}.json"
        file.parent.mkdir(parents=True, exist_ok=True)
        self.addCleanup(file.unlink, missing_ok=True)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(home)
        for text in ("{", '{"sessionId": "lead"}'):
            with self.subTest(text=text), mock.patch.object(acting, "_sessions", SESSIONS):
                file.write_text(text, encoding="utf-8")
                sent, said = box.settle("approve", "1")
                self.assertEqual((sent, "Open a question box" in said), ([], True), said)


if __name__ == "__main__":
    unittest.main()
