import isolation  # noqa: F401
import unittest

import test_move_state as base


def left(line):
    """The step a send-back left, as `came_back` in events.py reads it."""
    return line["by"] if line["type"] == "sent_back" else line.get("sender")


class SendBackSender(base.State):
    def test_each_moved_send_back_says_by_its_new_name_which_step_it_left(self):
        old, new = next(iter(base.move_state.load(base.move_state.TABLES)["steps"].items()))  # so the word swap has no old name to change here
        for kind, more in (("sent_back", {"by": old}), ("sent_to", {"by": "check", "sender": old})):
            with self.subTest(kind=kind):
                self.fresh()
                self.write("runs/shop--K-1.json", base.run("K-1", "running"))  # it says the log has format 1
                self.write("events.jsonl", [base.event(kind, step=old, verdict="FAILED", **more)])
                self.apply()
                (line,) = self.read("events.jsonl")
                self.assertEqual((line["step"], left(line)), (new, new))


if __name__ == "__main__":
    unittest.main()
