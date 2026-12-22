import isolation  # noqa: F401
import unittest

from test_own_folders import refused

from workshop.tools import agent_settings, refuses_acting

TYPES = (
    "herdr --session x pane run p ls",
    "herdr --session=x pane send-text p t",
    "herdr --machine m pane send-keys p enter",
    "herdr --session x agent prompt a t",
    "herdr pane --session x run p ls",
    "herdr agent --session x prompt a t",
    "env A=1 herdr --session x pane run p ls",
)
ACTS = TYPES + (
    "herdr --session x agent send-keys a enter",
    "herdr --session x agent start a",
    "herdr --session x terminal session control t",
    "herdr agent --session x send-keys a enter",
    "herdr terminal --session x session control t",
    "herdr terminal session --session x control t",
    "printf '%s' t | herdr --session x terminal session control t",
)
READS = (
    "herdr pane list",
    "herdr --session x pane list",
    "herdr --session x agent read a",
    "herdr --session x terminal session observe t",
    "herdr pane --session x read p",
    "herdr terminal --session x session observe t",
)


class RunAgentHerdrFlags(unittest.TestCase):
    def setUp(self):
        self.deny = agent_settings()["permissions"]["deny"]

    def test_the_writes_are_refused(self):
        self.assertEqual([c for c in ACTS if not refused(self.deny, "Bash", c)], [])

    def test_a_resumed_agent_is_still_refused(self):
        self.assertEqual([c for c in TYPES if not refuses_acting(c)], [])

    def test_the_reads_still_run(self):
        self.assertEqual([c for c in READS if refused(self.deny, "Bash", c) or refuses_acting(c)], [])


if __name__ == "__main__":
    unittest.main()
