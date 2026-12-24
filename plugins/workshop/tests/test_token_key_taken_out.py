"""What `gh` and `git` of an agent at work use once a person takes a token key out of the config: docs/reference/safety.md. A person who edits the config must not give a running agent more rights than it started with."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_no_token_in_env as env  # noqa: E402  # the module, so its own tests aren't collected here


class KeyTakenOut(env.Case):
    def after_taking_out(self, kind, key):
        """What `gh` and `git` print for an agent of this kind, once the config lacks this key."""
        self.use(env.BUILD, env.READ, env.LEAD)
        started = self.start(kind)
        self.assertEqual(self.said(started, f"gh x; {env.FILL}"), [env.KINDS[kind]] * 2)
        kept = [line for line in self.config.read_text(encoding="utf-8").splitlines() if not line.startswith(key)]
        self.config.write_text("\n".join(kept) + "\n", encoding="utf-8")
        return self.shell(started, f"gh x; {env.FILL}").stdout.split()

    def test_a_builder_never_moves_to_your_login(self):
        for kind in ("builder", "publisher"):
            with self.subTest(kind=kind):
                self.assertNotIn(env.YOURS, self.after_taking_out(kind, "agent_token_file"))

    def test_a_reader_never_moves_to_the_token_that_can_write(self):
        for kind in ("reader", "reviewer", "talk", "call"):
            with self.subTest(kind=kind):
                self.assertNotIn(env.BUILD, self.after_taking_out(kind, "read_only_token_file"))


if __name__ == "__main__":
    unittest.main()
