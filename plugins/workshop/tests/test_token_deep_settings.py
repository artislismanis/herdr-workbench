"""The settings file an old builder started with can be nested too deep to read. Its calls then never use your login: docs/reference/safety.md."""

import isolation  # noqa: F401
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_no_token_in_env as env  # noqa: E402  # the module, so its own tests aren't collected here


class DeepSettings(env.Case):
    def test_an_old_builder_goes_to_the_gh_from_workshop(self):
        _, session, seen = env.Starts.before_the_update(self, env.BUILD, env.READ)
        settings = self.home / "state" / "workshop" / "agent-settings" / f"{session}.json"
        held = json.dumps({"env": {"GH_TOKEN": env.BUILD}})
        settings.write_text(f'{held[:-1]}, "deep": {"[" * 200_000}{"]" * 200_000}}}', encoding="utf-8")
        (settings.parent / "sessions" / session).write_text("build", encoding="utf-8")  # the record comes just after the settings
        self.use("", env.READ)
        later = self.start("builder")[0][1]  # the local settings, now of a start on your login
        try:
            said = self.said(([later], session, seen), f"gh x; {env.FILL}")
        except RecursionError:
            self.fail("the deep settings stopped the hook, so the builder stays on its local settings")
        self.assertEqual(said, [env.READ] * 2)


if __name__ == "__main__":
    unittest.main()
