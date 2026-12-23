"""Two machines send to one store, and neither has a `host` label."""

import isolation  # noqa: F401
import io
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest import mock

from test_otel import Telemetry, attributes
from workshop.features import otel
from workshop.store import Store

INDEXED = ("service.name", "service.namespace", "service.instance.id", "host")  # what Loki tells streams apart by


class Streams(Telemetry):
    def test_two_machines_with_no_host_label_share_no_stream(self):
        other = SimpleNamespace(store=Store(self.folder / "other"))
        machines = (("box-a", self.engine), ("box-b", other))

        def on(name, act):
            with mock.patch("socket.gethostname", return_value=name), mock.patch("platform.node", return_value=name), redirect_stdout(io.StringIO()):
                act()

        def streams():
            found = [attributes(body["resourceLogs"][0]["resource"]) for _, _, body, _ in self.server.got]
            self.server.got.clear()
            return [tuple(one.get(key) for key in INDEXED) for one in found]

        self.set_up()
        for name, engine in machines:
            engine.store.note("r", "7", "resumed")
            on(name, lambda: otel.send_past(engine, {}, ["send-past"], None))
        past = streams()
        for name, engine in machines:
            on(name, lambda: otel.consult(engine, {}))
            engine.store.note("r", "7", "ready")
            on(name, lambda: otel.consult(engine, {}))
        live = streams()
        for found in (past, live):
            self.assertEqual(len(found), 2)
            self.assertNotEqual(found[0], found[1])


if __name__ == "__main__":
    unittest.main()
