import isolation  # noqa: F401
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from workshop.backlog import SNAPSHOT
from workshop.board import DELIVERY, NOW, OPERATE, REVIEW, Board
from workshop.engine import Engine
from workshop.store import Run, Store
from board_fakes import PIPELINE, WIDE, joined, pr

HOUR = 3600.0
GATED = {"name": "x", "steps": [{"id": "build", "kind": "agent", "prompt": "tasks.md"}, {"id": "release", "kind": "gate", "report": "build"}]}
MERGED = {"state": "merged", "move": "done"}


def make(key, state="working", **fields):
    return Run(repo="r", key=key, repo_path="/", base="main", **{"pipeline": PIPELINE, **fields}, state=state)


class Standing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name))
        self.now = time.time()
        engine = mock.Mock(store=self.store, tools=mock.Mock(), **{"queue_place.return_value": 0, "review_ready.return_value": False, "handover.return_value": "", "budget.return_value": None})
        engine.reviewable.side_effect = lambda found: Engine.reviewable(engine, found)
        engine.delivered.side_effect = lambda found: Engine.delivered(engine, found)
        engine.throttle.hold_new.return_value = ""
        engine.throttle.pace.return_value = {"5h": (10, 3600)}
        self.clock = [self.now]
        self.board = Board(engine, {"repos": {}, "throttle": {"hours": {day: [9, 17] for day in ("mon", "tue", "wed", "thu", "fri")}}}, lambda: self.clock[0])

    def put(self, *runs, prs=(), moved=()):
        for found in runs:
            self.store.save(found)
        for key in moved:
            self.store.note("r", key, "claimed", override=False, restart=False)
        self.store.write(SNAPSHOT, {"repos": {}, "prs": {"polled_at": 1.0, "error": "", "items": list(prs)}})
        self.board.seen = None
        self.board.reload()

    def under(self, tab, heading="Needs you"):
        """The refs of the rows under one heading of a tab."""
        self.board.tab, self.board.shown = tab, False
        found, current = [], ""
        for line in self.board.lines(WIDE):
            if line.text.startswith("─ "):
                current = line.text[2:]
            elif line.ref and current.startswith(heading):
                found.append(line.ref)
        return found

    def screen(self, tab):
        self.board.tab, self.board.shown = tab, False
        return joined(self.board.lines(WIDE))


class AfterTheMerge(Standing):
    def release(self, **fields):
        return make("649", "held", reason="gate", **{"pr": "u", "opened": True, "merged_by": "them", "deployed": "preprod", "pipeline": GATED, "step": 1, "detail": "Release?", **fields})

    def test_a_real_ask_after_the_merge_shows_once_on_operate_and_on_now(self):
        self.put(self.release(), prs=[pr("u", mine=True, **MERGED)])
        self.assertEqual(self.under(OPERATE), [("r", "649")])
        self.assertEqual(self.under(REVIEW), [])
        self.assertEqual(self.under(NOW), [("r", "649")])
        self.assertEqual([w.ref for w in self.board.waiting()], [("r", "649")])

    def test_the_after_merge_step_with_no_environment_set_is_on_operate_too(self):
        self.put(self.release(deployed=""), prs=[pr("u", mine=True, **MERGED)])
        self.assertEqual(self.under(OPERATE), [("r", "649")])
        self.assertEqual(self.under(NOW), [("r", "649")])
        self.assertEqual([w.tab for w in self.board.waiting()], ["Operate"])


class StaleAsks(Standing):
    def stale(self):
        helper = make("reply-723", "held", reason="gate", pr="u", replying=True, detail="Which?")
        delivery = make("5", "held", reason="gate", pr="v", opened=True, pipeline=GATED, step=1, detail="Merge?")
        return helper, delivery, [pr("u", mine=True, **MERGED), pr("v", mine=True, **MERGED)]

    def test_a_helper_and_a_delivery_waiting_on_a_merged_pr_settle(self):
        helper, delivery, prs = self.stale()
        self.put(helper, delivery, prs=prs)
        self.assertEqual(self.board.waiting(), [])
        self.assertEqual([self.under(tab) for tab in (NOW, DELIVERY, REVIEW, OPERATE)], [[]] * 4)
        self.assertNotIn("decide", self.screen(NOW) + self.screen(REVIEW))
        self.assertIn("Done lately 2", self.screen(REVIEW))
