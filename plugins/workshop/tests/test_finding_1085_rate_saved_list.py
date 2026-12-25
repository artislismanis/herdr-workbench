"""The rating timer writes no label on a work item that only a saved answer of GitHub calls ready."""

import isolation  # noqa: F401
import contextlib
import io
import json
import unittest
from unittest import mock

import test_etags
from workshop.features import rate
from workshop.shell import ToolError
from workshop.store import Store


class RateSavedList(unittest.TestCase):
    setUp = test_etags.Etags.setUp
    answer = test_etags.Etags.answer
    saved = test_etags.Etags.saved

    def test_the_timer_rates_no_work_item_that_only_a_saved_answer_calls_ready(self):
        self.answer(test_etags.READY, [])
        self.answer("user", {"login": "me"})
        self.assertEqual(self.source.ready(), [])
        (saved,) = self.saved()
        saved.write_text(saved.read_text().replace('"answer": []', '"answer": [{"number": 2}]'))

        labels = [{"name": "size-s"}]  # no `ai` label, so it isn't queued
        self.answer(test_etags.ISSUE, test_etags.issue(2, labels=labels, author_association="OWNER"))
        history = {"state": "OPEN", "createdAt": "2026-01-01T00:00:00Z", "lastEditedAt": None, "author": {"login": "me", "__typename": "User"}, "editor": None} | {part: {"nodes": []} for part in ("comments", "timelineItems", "blockedBy")}
        self.answer("graphql", {"data": {"repository": {"issue": history | {"labels": {"nodes": labels}}}}})
        self.answer(f"{test_etags.ISSUE}/timeline", [[]])
        self.answer("view", {"title": "T", "body": "B", "url": "u", "comments": [], "labels": labels})
        self.answer("create", "")
        self.answer("edit", "")

        engine = mock.Mock(store=Store(self.root / "runs"))
        engine.clock.return_value = 1000.0
        engine.in_order.side_effect = lambda _, keys: keys
        engine.tools.claude.return_value = {"result": "low | sure | easy to undo", "turns": 1, "model": "m", "tokens_in": 1, "tokens_out": 1, "minutes": 0.1, "usd": 0.01}
        cfg = {"repos": {"one": {"path": str(self.source.repo), "source": "github"}}}
        with contextlib.redirect_stdout(io.StringIO()), contextlib.suppress(ToolError):
            rate.rate(engine, cfg, ["rate"])

        calls = [json.loads(line) for line in (self.root / "calls").read_text().splitlines()]
        self.assertEqual([call for call in calls if call[:2] == ["issue", "edit"]], [])
        engine.tools.claude.assert_not_called()


if __name__ == "__main__":
    unittest.main()
