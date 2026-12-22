"""The collector sends requests on in any order, and Loki drops what comes over an hour late to a stream."""

import isolation  # noqa: F401
import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from test_otel import Telemetry, attributes, records
from workshop.features import otel


class Order(Telemetry):
    def test_requests_that_share_a_stream_hold_events_within_an_hour(self):
        self.on()
        start = datetime(2026, 12, 1, tzinfo=timezone.utc)
        with (self.store.root / "events.jsonl").open("a", encoding="utf-8") as log:
            for n in range(150):
                at = (start + timedelta(minutes=3 * n + 27 * max(0, n - 20))).isoformat()
                log.write(json.dumps({"at": at, "type": "resumed", "repo": "r", "key": "7"}) + "\n")
        self.server.reply = lambda body: (503, {})
        self.tick()
        self.server.reply = lambda body: (200, {})
        with mock.patch.object(otel, "LIMIT", 60):
            self.tick()
        streams = {}
        for _, _, body, status in self.server.got:
            if status == 200:
                name = attributes(body["resourceLogs"][0]["resource"])["service.namespace"]
                streams.setdefault(name, []).extend(int(one["timeUnixNano"]) // 10**9 for one in records(body))
        self.assertEqual(sum(map(len, streams.values())), 150)
        self.assertLess(len(streams), 150)  # a name each would pass Loki's limit on streams
        widest = max(max(times) - min(times) for times in streams.values())
        self.assertLessEqual(widest, 3600)


if __name__ == "__main__":
    unittest.main()
