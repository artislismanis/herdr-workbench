"""Agents are refused a kill by name or pattern, and a kill of process id 0 or a negative id."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_own_folders import refused  # noqa: E402
from workshop.tools import agent_settings  # noqa: E402

REAL = (
    'pkill -f "unittest discover"; sleep 1; cd /w/plugins/workshop && (PYTHONPATH=. python3 -m unittest discover -s tests -v > /tmp/full2.out 2>&1; echo DONE >> /tmp/full2.out) > /dev/null',
    'pkill -f "unittest discover"; for f in tests/test_engine*.py; do (PYTHONPATH=. timeout 500 python3 -m unittest discover -s tests -p "$(basename $f)" 2>&1 | tail -4) & done; wait',
)
WIDE = (
    "pkill -f x", "pkill python3", "killall python3", "/usr/bin/pkill -f x", "/usr/bin/killall x",
    "kill $(pgrep -f x)", "kill `pgrep -f x`", "kill -9 $(pgrep -f x)", "pgrep -f x | xargs kill", "kill $(pidof python3)",
    "kill 0", "kill -9 0", "kill -s TERM 0",
    "kill -- -123", "kill -9 -123", "kill -TERM -1", "kill -9 -$pgid",
)
SINGLE = ("kill 123", "kill -9 123", "kill -TERM 123", "kill -s TERM 123", "kill -0 123", 'kill "$pid"', "kill $!", "kill %1", "pgrep -f x", "pidof python3")

NAMED = ('git commit -m "stop pkill -f x"', "grep -rn killall docs", "echo pkill", "rg a=b pkill", "git commit -m 'a=b killall x'")


class Kills(unittest.TestCase):
    def deny(self, **kwargs) -> list[str]:
        return agent_settings(Path("/w"), **kwargs)["permissions"]["deny"]

    def test_the_two_commands_that_ended_runs_are_refused(self):
        for command in REAL:
            self.assertTrue(refused(self.deny(), "Bash", command), command)

    def test_wide_kills_are_refused_bare_and_wrapped(self):
        deny = self.deny()
        for command in WIDE:
            for wrapped in (command, f"sh -c '{command}'", f'bash -c "{command}"', f"bash -lc '{command}'", f"zsh -c '{command}'"):
                self.assertTrue(refused(deny, "Bash", wrapped), wrapped)

    def test_a_kill_of_one_positive_id_still_runs(self):
        deny = self.deny()
        for command in SINGLE:
            self.assertEqual(refused(deny, "Bash", command), [], command)
            self.assertEqual(refused(deny, "Bash", f"sh -c '{command}'"), [], command)

    def test_a_command_that_only_names_pkill_or_killall_still_runs(self):
        for command in NAMED:
            self.assertEqual(refused(self.deny(), "Bash", command), [], command)

    def test_a_leading_assignment_refuses_them_still(self):
        for command in ("FOO=1 pkill -f x", "FOO=1 killall python3"):
            self.assertTrue(refused(self.deny(), "Bash", command), command)

    def test_the_lead_tab_is_spared_them(self):
        self.assertFalse(refused(agent_settings(Path("/w"), kills=False)["permissions"]["deny"], "Bash", "pkill -f x"))

    def test_every_start_holds_them(self):
        for settings in (agent_settings(), agent_settings(base="main"), agent_settings(servers=["slack"]), agent_settings(issues=False, prepare=False)):
            self.assertTrue(refused(settings["permissions"]["deny"], "Bash", "pkill -f x"))


if __name__ == "__main__":
    unittest.main()
