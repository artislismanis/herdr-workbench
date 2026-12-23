"""A config with `advisor` on a shared agent that loaded before the shipped advisors went still loads."""

import isolation  # noqa: F401
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workshop.pipeline import load
from workshop.profiles import table

TOOLS = 'tools = ["Bash", "Read", "Write", "Edit"]\n'


class Finding(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        patch = mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": str(self.folder), "WORKSHOP_REPOS": str(Path(tempfile.mkdtemp()))})
        patch.start()
        self.addCleanup(patch.stop)

    def test_an_advisor_on_one_step_of_a_shared_agent_loads(self):
        (self.folder / "mine.toml").write_text('steps = ["tasks", "implement", "pr-text"]\n\n[step.tasks]\nread_only = false\neffort = "medium"\nadvisor = "opus"\n' + TOOLS + '\n[step.implement]\nfresh = false\nmodel = "opus"\neffort = "medium"\n' + TOOLS)
        load("mine")

    def test_a_replaced_cell_with_an_empty_advisor_loads_on_ticket_solo(self):
        cell = {"pipeline": "ticket-solo", "step": {"implement": {"model": "opus", "effort": "medium", "advisor": ""}}}
        table({"profiles": {"S-low": cell}}, self.folder, "r")


if __name__ == "__main__":
    unittest.main()
