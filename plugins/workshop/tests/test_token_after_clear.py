"""Which token an agent gets after a `/clear`, or a resume on settings that a later start wrote, once a person takes a token key out of the config: docs/reference/safety.md."""

import isolation  # noqa: F401
import sys
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_no_token_in_env as env  # noqa: E402  # the module, so its own tests aren't collected here


class NewSession(env.Case):
    def without_key(self, key):
        kept = [line for line in self.config.read_text(encoding="utf-8").splitlines() if not line.startswith(key)]
        self.config.write_text("\n".join(kept) + "\n", encoding="utf-8")

    def test_a_reader_after_a_clear_never_moves_to_the_token_that_can_write(self):
        for kind in ("reader", "reviewer", "talk", "call"):
            for resumed in (False, True):  # a resume has the local settings alone, which only a run agent has
                for cleared_first in (True, False):
                    self.use(env.BUILD, env.READ)
                    files, _, _ = self.start(kind)
                    cleared = (files[resumed and len(files) > 1:], f"cleared-{kind}-{resumed}-{cleared_first}", {})
                    if cleared_first:
                        self.assertEqual(self.said(cleared, f"gh x; {env.FILL}"), [env.READ] * 2)
                    self.without_key("read_only_token_file")
                    with self.subTest(kind=kind, resumed=resumed, cleared_first=cleared_first):
                        self.assertEqual(self.shell(cleared, f"gh x; {env.FILL}").stdout, "")

    def test_a_hook_of_a_later_start_changes_no_token_of_a_session_after_a_clear(self):
        """The agent is live, so Claude Code adds the local settings that the later start wrote to those it started with, which win. Both sets of hooks run at once."""
        both, build, read, none = (env.BUILD, env.READ), (env.BUILD, ""), ("", env.READ), ("", "")
        for before, after, wanted in ((both, build, []), (both, read, [env.READ] * 2), (both, none, []), (read, build, []), (build, both, [env.BUILD] * 2), (build, read, [env.READ] * 2)):
            for kind in ("builder", "reader"):
                if (kind, before) == ("builder", read):
                    continue  # it runs on your login, and has no settings of its own for a token
                self.use(*before)
                own = self.start(kind)[0][0]
                self.use(*after)
                for later in ("builder", "reader"):
                    local = self.start(later)[0][1]
                    hooks = [settings.get("hooks", {}).get("SessionStart", []) for settings in (own, local)]
                    for order in (hooks, hooks[::-1]):
                        merged = {"env": local.get("env", {}) | own["env"], "hooks": {"SessionStart": sum(order, [])}}
                        with self.subTest(before=before, after=after, kind=kind, later=later, own_first=order is hooks):
                            self.assertEqual(self.shell(([merged], f"cleared-{uuid.uuid4()}", {}), f"gh x; {env.FILL}").stdout.split(), wanted)

    def test_with_only_the_agent_key_a_session_after_a_clear_keeps_working(self):
        self.use(env.BUILD)
        for kind in ("builder", "reader", "talk", "call"):
            files, _, _ = self.start(kind)
            for place, settings in enumerate(files):
                self.assertEqual(self.said(([settings], f"cleared-{kind}-{place}", {}), f"gh x; {env.FILL}"), [env.BUILD] * 2, kind)

    def test_a_builder_that_resumes_on_the_settings_of_a_later_one_never_gets_your_login(self):
        for read in (env.READ, ""):
            self.use(env.BUILD, read)
            _, session, _ = self.start("builder")
            self.use("", read)
            later = self.start("builder")[0][1]
            self.assertFalse(env.ours(later.get("env", {})))
            with self.subTest(read=read):
                self.assertEqual(self.shell(([later], session, {}), f"gh x; {env.FILL}").stdout, "")


if __name__ == "__main__":
    unittest.main()
