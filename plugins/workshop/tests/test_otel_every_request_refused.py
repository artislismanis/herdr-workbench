"""A server that answers 400 to every request is at fault, not the events."""

import isolation  # noqa: F401
import unittest

from test_otel import Telemetry


class EveryRequestRefused(Telemetry):
    def test_no_event_is_skipped_for_good(self):
        self.on()
        self.note("resumed")
        self.note("ready")
        self.server.reply = lambda body: (400, {})
        self.tick()
        self.server.reply = lambda body: (200, {})
        self.tick()
        taken = [record["body"]["stringValue"] for _, _, body, status in self.server.got if status == 200 for resource in body.get("resourceLogs", []) for scope in resource["scopeLogs"] for record in scope["logRecords"]]
        self.assertEqual(taken, ["resumed", "ready"])


if __name__ == "__main__":
    unittest.main()
