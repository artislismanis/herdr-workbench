"""A stop that can take no command still shows its choices: docs/reference/commands.md, Answering a stop."""

import isolation  # noqa: F401
import unittest

import test_send_to


class NoCommand(test_send_to.Sends):
    def test_the_choices_of_a_stop_that_takes_no_command_can_be_read(self):
        for pipeline, step, fields in (("sweep-docs", "decide", {}), ("gated", "approve", {"merged_by": "them"})):
            with self.subTest(pipeline=pipeline):
                self.setUp()
                run = self.at(step, "wait", pipeline, reason_code="broken", **fields)
                options, _, _ = self.engine.choices(run)
                self.assertEqual(options, [])


for name in [name for name in dir(test_send_to.Sends) if name.startswith("test_")]:
    setattr(NoCommand, name, None)  # its tests run in test_send_to.py


if __name__ == "__main__":
    unittest.main()
