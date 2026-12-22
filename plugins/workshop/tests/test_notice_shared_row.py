import isolation  # noqa: F401
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

from fakes import FakeThrottle, FakeTools
from test_board_regression import make

from workshop import tick
from workshop.engine import Engine
from workshop.store import Store

URL = "https://github.com/o/r/pull/5"


class SharedRow(unittest.TestCase):
    def test_each_stopped_run_on_one_pr_is_named_once(self):
        root = Path(tempfile.mkdtemp())
        store, sent = Store(root / "state"), []
        tools = FakeTools(root)
        tools.notify = lambda title, body: sent.append(f"{title} {body}")
        engine = Engine(tools, store, lambda run: None, FakeThrottle())
        at = datetime(2026, 11, 9, 2)
        for key, extra in (("DE-71", {}), ("rv-5", {"replying": True})):
            run = make(key, "parked", reason="It broke.", pr=URL, **extra)
            store.save(run)
            with mock.patch("workshop.store.now", return_value=at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")):
                store.event(run, "parked", reason=run.reason)
        for minutes in (35, 40, 180):
            with mock.patch.object(tick.time, "time", return_value=at.timestamp() + minutes * 60):
                tick.look_after(engine, {"repos": {}})
        self.assertEqual([sum(key in text for text in sent) for key in ("DE-71", "rv-5")], [1, 1], sent)


if __name__ == "__main__":
    unittest.main()
