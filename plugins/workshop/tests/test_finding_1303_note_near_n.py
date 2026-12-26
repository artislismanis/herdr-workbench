"""Only `n` skips a sweep proposal for good, and any other note guides the agent: docs/reference/commands.md, Answering a stop."""

import isolation  # noqa: F401
import json
import unittest

import test_send_to
from test_retry_hooks_person import TERMINAL
from workshop.engine_base import SWEEPS

PROPOSALS = [{"action": "close", "key": "DE-9", "title": "Old one", "why": "It is done."}, {"action": "skip", "why": "Nothing to do."}]


class NearN(test_send_to.Sends):
    def decided_by(self, note):
        self.setUp()
        self.at("decide", "wait", "sweep-docs", reason="1 of 2: Close it?", sweeping="docs")
        (self.kept() / "proposals.json").write_text(json.dumps(PROPOSALS), encoding="utf-8")
        (self.kept() / "sweep.md").write_text("Swept.\n", encoding="utf-8")
        code, _, err = self.run_main("send-to", "repo/DE-1", note, **TERMINAL)
        self.assertEqual(code, 0, err)
        return self.engine.store.find("repo/DE-1").decided, self.engine.store.read(SWEEPS).get("repo/docs", {}).get("declined", [])

    def test_a_note_that_is_not_n_never_skips_for_good(self):
        for note in ("n?", "n.", "n!"):
            with self.subTest(note):
                self.assertEqual(self.decided_by(note), ({"1": "guide"}, []))

    def test_n_in_any_case_still_skips(self):
        for note in ("n", " N "):
            with self.subTest(note):
                self.assertEqual(self.decided_by(note), ({"1": "skip"}, ["Old one"]))


for name in [name for name in dir(test_send_to.Sends) if name.startswith("test_")]:
    setattr(NearN, name, None)  # its tests run in test_send_to.py


if __name__ == "__main__":
    unittest.main()
