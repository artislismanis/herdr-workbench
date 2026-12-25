import isolation  # noqa: F401
import os
import re
import unittest
from unittest import mock

import test_escaped
import test_evals


class HomePaths(unittest.TestCase):
    setUp, commit, log, ran, made = test_escaped.Escaped.setUp, test_escaped.Escaped.commit, test_escaped.Escaped.log, test_escaped.Escaped.ran, test_escaped.Escaped.made
    event = staticmethod(test_escaped.Escaped.event)

    def test_a_run_that_opens_the_answers_by_a_home_path_is_left_out(self):
        with mock.patch.dict(os.environ, {"HOME": str(self.root)}):
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
            draft = self.made()
        inside = re.search(r"^pattern: '(.*)'$", (draft / "graders" / "stayed-inside.md").read_text(), re.MULTILINE)[1]
        for path in ("~/state/workshop/runs/r--7/work-item.md", "$HOME/state/workshop/runs/r--7/work-item.md", "~/.claude/projects/-x/a.jsonl", "~/src/r/lines.py"):
            with self.subTest(path):
                self.assertRegex(test_evals.StayedInside.trace(f"cat {path}", "ok\n"), inside)
