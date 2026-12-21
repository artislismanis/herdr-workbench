import isolation  # noqa: F401
import unittest

from workshop import boardview
from workshop.store import Run

STEPS = {"name": "x", "steps": [{"id": "release", "kind": "gate", "report": "release"}]}


class DeployedSidebar(unittest.TestCase):
    def test_a_run_held_for_release_steps_starts_with_held(self):
        held = Run(repo="r", key="1", repo_path="/", base="main", pipeline=STEPS, state="held", reason="release", detail="It's in prod, and it has release steps to do by hand.", deployed="prod", merged_by="someone")
        standing = boardview.Standing([held], [], lambda run: False, [], 0.0)
        self.assertTrue(standing.sidebar(held).startswith("held"), standing.sidebar(held))
