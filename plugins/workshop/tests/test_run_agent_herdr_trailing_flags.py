"""herdr reads --session wherever it sits, so it can follow the words too."""

import isolation  # noqa: F401
import unittest

from test_own_folders import refused

from workshop.tools import agent_settings, refuses_acting

ACTS = (
    "herdr agent send-keys a enter --session x",
    "herdr agent send-keys a enter --session=x",
    "herdr agent send-keys --session x a enter",
    "herdr agent start a --kind claude --pane p --session x",
    "herdr terminal session control t --session x",
    "herdr terminal session control t --takeover --session=x",
)
KEPT = (
    "herdr agent send-keys a enter",
    "herdr agent start a --kind claude --pane p",
    "herdr terminal session control t --takeover",
)


class RunAgentHerdrTrailingFlags(unittest.TestCase):
    def setUp(self):
        self.deny = agent_settings()["permissions"]["deny"]

    def test_the_writes_are_refused(self):
        self.assertEqual([c for c in ACTS if not refused(self.deny, "Bash", c)], [])
        self.assertEqual([c for c in ACTS if not refuses_acting(c)], [])  # the guard on a resumed agent

    def test_the_plain_forms_still_run(self):
        self.assertEqual([c for c in KEPT if refused(self.deny, "Bash", c) or refuses_acting(c)], [])


if __name__ == "__main__":
    unittest.main()
