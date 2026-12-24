"""A command after a heredoc whose end is never found is seen or stops the run: features/diff_rules.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_diff_rules import rule  # noqa: E402
from fakes import Case  # noqa: E402
from test_diff_rules import BASE  # noqa: E402

PUSH = rule("refuse", "no forced push", commands=["git push *+*"])
# Bash runs the push in each: the `<<` is a sum, or the heredoc ends with the same `\r` it starts with.
LOST = ("echo $(( ((1+2)) << 2 ))\ngit push origin +x", "((x = (1+(2)) << 3))\ngit push origin +x", "cat <<EOF\r\nhi\r\nEOF\r\ngit push origin +x")


class LostCommands(Case):
    def test_a_push_after_what_looks_like_an_open_heredoc_stops_the_run(self):
        for command in LOST:
            with self.subTest(command):
                self.setUp()
                self.tools.files_at[BASE] = PUSH
                run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
                self.tools.ran = {"a": command}
                run = self.finish_agent(run, run.step_agent or run.agent, "implement")
                self.assertEqual(run.status, "parked")


if __name__ == "__main__":
    unittest.main()
