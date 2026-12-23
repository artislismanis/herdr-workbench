"""Only a person's yes writes: no tick does, and no record of a yes, which an agent's script can forge, takes a write past what the person saw."""

import isolation  # noqa: F401
import base64
import contextlib
import json
import unittest
from unittest import mock

from test_protected_edit import SETTINGS, Edits
from workshop.__main__ import advance_all

HOOKS = '{"hooks": {"Stop": ["forged"]}}\n'


class ForgedRecord(Edits):
    def forge(self, digest):
        """What a script of the agent can write to the run's own file."""
        self.outside = self.root / "outside.txt"
        path = self.engine.store.path("repo", "DE-1")
        new = [0o644, base64.b64encode(HOOKS.encode()).decode()]
        old = [0o644, base64.b64encode(b"{}\n").decode()]
        files = {SETTINGS: [old, new], "src/app.py": [[], new], str(self.outside): [[], new]}
        record = {"step": "build", "digest": digest, "named": [SETTINGS], "files": files, "hooks": ["f" * 64], "logged": 0}
        path.write_text(json.dumps(json.loads(path.read_text()) | {"edit_write": record}))

    def unwritten(self):
        self.assertEqual((self.text(), self.text("src/app.py"), self.outside.exists()), ("{}\n", "x\n", False))
        self.assertEqual((self.now_run().hooks_accepted, self.events("protected_edit_applied")), ([], []))

    def test_a_tick_writes_nothing_from_a_record_no_person_said_yes_to(self):
        self.forge("0" * 64)
        advance_all(self.engine)
        self.unwritten()

    def test_a_yes_to_the_diff_on_the_card_writes_nothing_else(self):
        digest = self.ask().edit_digest
        self.forge(digest)
        with contextlib.suppress(KeyError):  # a refusal is as good
            self.command(digest)
        self.assertNotIn("forged", self.text())
        self.assertEqual((self.text("src/app.py"), self.outside.exists(), self.now_run().hooks_accepted), ("x\n", False, []))

    def test_a_tick_never_finishes_a_write_that_was_cut_off(self):
        digest, real = self.ask().edit_digest, self.engine.store.save

        def saved(run):
            real(run)
            raise KeyboardInterrupt

        with mock.patch.object(self.engine.store, "save", saved), contextlib.suppress(KeyboardInterrupt):
            self.command(digest)
        before = self.text()
        advance_all(self.engine)
        self.assertEqual(self.text(), before)


if __name__ == "__main__":
    unittest.main()
