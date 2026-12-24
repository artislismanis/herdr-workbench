"""A command that Bash runs inside a sum, or after one, is seen or stops the run: features/diff_rules.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fakes import Case  # noqa: E402
from test_diff_rules import BASE, rule  # noqa: E402

PUSH = "git push origin +x"
# Bash runs the push in each. Quotes and `#` mean nothing in a sum, and `<<` is a shift in `$[...]` and in an index.
SUMS = (
    f"echo $(( ((1)) + '$({PUSH})' ))",
    f"(( ((1)) + '$({PUSH})' ))",
    f"echo \"$(( ((1)) + '$({PUSH})' ))\"",
    f"echo $(( ((1)) #$({PUSH})\n))",
    f"echo $[ 1 << 2 ]\n{PUSH}\n2",
    f"a[1<<2]=3\n{PUSH}\n2]=3",
)


class DeepSums(Case):
    def ends(self, command):
        self.setUp()
        self.tools.files_at[BASE] = rule("refuse", "no forced push", commands=["git push *+*"])
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.tools.ran = {"a": command}
        return self.finish_agent(run, run.step_agent or run.agent, "implement")

    def test_a_push_in_or_after_a_sum_stops_the_run(self):
        for command in SUMS:
            with self.subTest(command):
                self.assertEqual(self.ends(command).status, "parked")

    def test_a_sum_with_no_push_stops_nothing(self):
        for command in ("echo $(( ((1)) + 2 ))", "echo $[ 1 + 2 ]\nls", "[[ -f a ]] && cat <<EOF\nhi\nEOF"):
            with self.subTest(command):
                run = self.ends(command)
                self.assertEqual(run.status, "running", run.reason)


if __name__ == "__main__":
    unittest.main()
