"""A draft or talk that comes back from a stop has only now started to wait on you."""

import isolation  # noqa: F401
import json
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import test_engine_keeping as keeping
import test_engine_planning as planning
from workshop.boardview import Standing
from workshop.engine_base import Park
from workshop.remind import notice

PR = "https://example.test/pr/1"
AGENT = "ws-fd420d-de-1-restack-1"
TURN = "Your turn on interview-work-item-requirements: g on the board goes there."


def age(engine, kind, seconds):
    """Moves every logged event of one kind into the past."""
    log = engine.store.root / "events.jsonl"
    events = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    then = (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat(timespec="seconds")
    log.write_text("".join(json.dumps(e | {"at": then} if e.get("held_as", e["type"]) == kind else e) + "\n" for e in events), encoding="utf-8")


def look(engine, after=0):
    now, sent = time.time() + after, []
    notice(engine.store, Standing.of(engine.store, engine.reviewable, now), now, lambda title, body: sent.append(body))
    return sent


class BackFromARestack(keeping.Case):
    below, start, stacked = keeping.Stacked.below, keeping.Stacked.start, keeping.Stacked.stacked

    def drafts(self, after=0):
        return [body for body in look(self.engine, after) if body.startswith(PR)]

    def test_no_draft_notice_a_minute_after_a_stopped_restack_lands(self):
        self.now = time.time()
        run = self.stacked(pr=PR)
        run.step = len(run.pipeline["steps"])
        self.engine.save(run)
        self.engine.store.event(run, "finished", pr=PR)
        age(self.engine, "finished", 2 * 86400)
        self.assertEqual(len(self.drafts()), 1)

        self.tools.tips, self.tools.ancestor, self.tools.conflict = {"workshop/de-0": "new"}, False, True
        run = self.engine.advance(self.engine.restack(run))
        self.engine._park(run, "The conflict needs a look.", "conflict")
        self.engine.save(run)
        age(self.engine, "stop", 3600)
        self.assertEqual(look(self.engine).count("The conflict needs a look."), 1)

        run = self.engine.resume(run)
        run = self.finish_agent(run, run.step_agent or AGENT, "restack", "VERDICT: DONE\n")
        self.assertEqual((run.stands, run.with_you), ("finished", True))
        self.assertEqual(self.drafts(after=60), [])


class BackFromAStoppedTalk(unittest.TestCase):
    setUp, start = planning.Prepare.setUp, planning.Prepare.start

    def test_no_second_turn_notice_as_soon_as_you_resume_a_stopped_talk(self):
        self.now[0] = time.time() - 7200
        run = self.start()
        self.tools.statuses[run.step_agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(look(self.engine).count(TURN), 1)

        with mock.patch.object(self.engine, "_prepare", side_effect=Park("The pane is lost.")):
            run = self.engine.advance(run)
        self.assertEqual(run.stands, "stop")
        age(self.engine, "stop", 3600)
        self.assertEqual(look(self.engine).count("The pane is lost."), 1)

        self.now[0] = time.time()
        self.engine.resume(run)
        self.assertEqual(look(self.engine, after=60).count(TURN), 0)


if __name__ == "__main__":
    unittest.main()
