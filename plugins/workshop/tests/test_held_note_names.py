import isolation  # noqa: F401
import unittest

from workshop import boardview
from workshop.store import Run

STEPS = {"name": "x", "steps": [{"id": "copilot", "kind": "copilot"}]}


class HeldRowNames(unittest.TestCase):
    def test_the_row_keeps_the_capitals_inside_a_name(self):
        held = Run(repo="r", key="1", repo_path="/", base="main", pipeline=STEPS, state="held", reason="copilot-tool", detail="GitHub didn't request a Copilot review.")
        row = next(line for line in boardview.deliveries([held], [], lambda r: "T", 200) if line.run)
        self.assertIn("copilot-tool: GitHub didn't request", row.text)
