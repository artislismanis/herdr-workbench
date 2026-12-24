"""A command after a value, or in a function without braces, is seen or stops the run: features/diff_rules.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fakes import Case  # noqa: E402
from test_diff_rules import BASE, rule  # noqa: E402

PUSH = "git push origin +x"
# Bash runs the push in each.
HIDDEN = (
    f"A=$(basename $(dirname $(dirname $(dirname $(readlink -f $0))))) {PUSH}",
    f"A=$( (echo $((1 + (2 * 3)))) ) {PUSH}",
    f"A=${{x// /{{}} {PUSH}",
    f"A=\"${{x:-{{\"a b\"}}\" {PUSH}",
    f"function f if {PUSH}; then ls; fi; f",
    f"function f while {PUSH}; do break; done; f",
)
PLAIN = (
    "A=$(basename $(dirname $(readlink -f $0))) ls",
    "A=(a b)",
    "A='{ (' B=\"it's (\" ls",
    "A=${x// /_}",
    "function f { ls; }; f",
)


class DeepValues(Case):
    def ends(self, command):
        self.setUp()
        self.tools.files_at[BASE] = rule("refuse", "no forced push", commands=["git push *+*"])
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.tools.ran = {"a": command}
        return self.finish_agent(run, run.step_agent or run.agent, "implement")

    def test_a_push_after_a_value_or_in_a_bare_function_stops_the_run(self):
        for command in HIDDEN:
            with self.subTest(command):
                self.assertEqual(self.ends(command).status, "parked")

    def test_a_value_with_no_push_after_it_stops_nothing(self):
        for command in PLAIN:
            with self.subTest(command):
                run = self.ends(command)
                self.assertEqual(run.status, "running", run.reason)


if __name__ == "__main__":
    unittest.main()
