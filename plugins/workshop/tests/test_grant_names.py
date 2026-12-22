"""A grant on a step that isn't a list of names fails the pipeline check with its own error."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workshop.pipeline import PipelineError, expand, validate  # noqa: E402


class Names(unittest.TestCase):
    def test_a_grant_that_holds_a_list_or_a_table_fails_the_pipeline_check(self):
        for bad in ([["start"]], [{"name": "start"}]):
            with self.assertRaises(PipelineError, msg=bad):
                validate(expand({"steps": ["tasks", "implement"], "step": {"implement": {"workshop_commands": bad, "fresh": True}}}, "x"))


if __name__ == "__main__":
    unittest.main()
