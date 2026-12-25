"""A yes cut off after git wrote the files still ends with the diff applied and one line in the log, and the agent and the work item hear the truth."""

import isolation  # noqa: F401
import contextlib
import unittest
from unittest import mock

from test_protected_edit import Edits
from workshop.__main__ import advance_all

NEW = '{"a": 1}\n'


class CutAfterWrite(Edits):
    def cut_off(self, holder, name, when):
        """Workshop is stopped in this call, once the file holds the new text."""
        real = getattr(holder, name)

        def stopped(*args, **kwargs):
            if self.text() == NEW and when(*args):
                raise KeyboardInterrupt
            return real(*args, **kwargs)

        digest = self.ask().edit_digest
        with mock.patch.object(holder, name, stopped), contextlib.suppress(KeyboardInterrupt):  # a fix may never make this call
            self.command(digest)
        try:
            self.command(digest)
        except KeyError:
            pass  # the first yes may already count
        advance_all(self.engine)
        self.assertEqual(self.text(), NEW)
        self.assertEqual(len(self.events("protected_edit_applied")), 1)
        self.assertNotIn("answered in the agent's pane", str(self.source.reports))
        said = [*(path.read_text() for path in self.kept().glob("prompt-*.md")), *(prompt[-1] for prompt in self.tools.prompts)]
        self.assertIn("Workshop applied the diff", "\n".join(said))

    def test_while_it_reads_the_hooks(self):
        self.cut_off(self.engine, "_untrusted_hooks", lambda *_: True)

    def test_while_it_updates_the_sidebar(self):
        self.cut_off(self.engine, "show", lambda *_: True)

    def test_as_it_writes_the_log(self):
        self.cut_off(self.engine.store, "event", lambda run, kind, *_: kind == "protected_edit_applied")


if __name__ == "__main__":
    unittest.main()
