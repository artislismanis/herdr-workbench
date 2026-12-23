"""A store that answers, but slowly."""

import isolation  # noqa: F401
import time
import unittest
from unittest import mock

from test_otel import Telemetry, records
from workshop.features import otel


class Slow(Telemetry):
    def test_a_tick_that_got_events_out_doesnt_say_none_go(self):
        self.on()
        for _ in range(5):
            self.note("resumed")

        def slow(body):
            time.sleep(0.4)
            return 200, {}

        self.server.reply = slow
        with mock.patch.object(otel, "BATCH", 1), mock.patch.object(otel, "LIMIT", 1):
            said = self.tick()
        self.assertGreater(self.store.read(otel.STATE)["live"], 0)
        self.assertNotIn("aren't going out", said)

    def test_a_batch_slower_than_the_limit_still_gets_through(self):
        self.on()
        for _ in range(5):
            self.note("resumed")

        def by_size(body):
            time.sleep(0.3 * len(records(body)))
            return 200, {}

        self.server.reply = by_size
        with mock.patch.object(otel, "LIMIT", 1):
            for _ in range(8):
                self.tick()
        self.assertEqual(self.store.read(otel.STATE)["live"], (self.store.root / "events.jsonl").stat().st_size)


if __name__ == "__main__":
    unittest.main()
