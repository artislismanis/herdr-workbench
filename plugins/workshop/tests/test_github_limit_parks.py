"""A step that meets GitHub's hourly limit doesn't stop. It uses only what the engine had before the wait, so it runs on the old code too."""

import isolation  # noqa: F401
import os
import unittest
from unittest import mock

from fakes import Case
from workshop import shell

GH = """#!/bin/sh
echo "$@" >> "$GH_DIR/calls"
case "$*" in *" -i") cat "$GH_DIR/head-$2" 2>/dev/null;; esac
if [ -f "$GH_DIR/once" ]; then rm "$GH_DIR/once"; echo "API rate limit already exceeded" >&2; exit 1; fi
if [ -f "$GH_DIR/limited" ]; then echo "GraphQL: API rate limit already exceeded for user ID 1." >&2; exit 1; fi
if [ -f "$GH_DIR/reply" ]; then cat "$GH_DIR/reply"; else echo '{}'; fi
"""


class Parks(Case):
    def runs_on_a_used_up_limit(self, start):
        (self.root / "gh").write_text(GH)
        (self.root / "gh").chmod(0o755)
        (self.root / "limited").touch()
        work_item = self.source.get
        self.source.get = lambda key: (shell.run("gh", "issue", "view", key), work_item(key))[1]
        with mock.patch.dict(os.environ, {"PATH": f"{self.root}:{os.environ['PATH']}", "GH_DIR": str(self.root)}), mock.patch("time.sleep"):
            self.assertEqual(start().stands, "working")

    def test_a_step_that_cant_read_its_work_item_for_the_hourly_limit_stays_running(self):
        self.runs_on_a_used_up_limit(self.start)

    def test_a_draft_pr_step_does_too(self):
        steps = [{"id": "draft-pr", "stage": "Deliver", "kind": "draft_pr"}]
        self.runs_on_a_used_up_limit(lambda: self.engine.start("repo", "DE-1", self.root, "main", {"name": "x", "steps": steps}, self.source))


if __name__ == "__main__":
    unittest.main()
