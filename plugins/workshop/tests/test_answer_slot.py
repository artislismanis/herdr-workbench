import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.launch import bad_liveness, running  # noqa: E402
from workshop.boardview import doing  # noqa: E402
from workshop.tick import resume_answers, set_room, tick  # noqa: E402
from fakes import Case, to_draft  # noqa: E402


class AnswerWaitsForASlot(Case):
    def asked(self):
        run = self.start()
        (self.kept() / "ask.md").write_text("Ask: Which API?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        self.tools.statuses["ws-fd420d-de-1"] = "idle"
        return self.engine.advance(run)

    def setUp(self):
        super().setUp()
        self.full = False
        self.engine.full = lambda: self.full

    def test_an_answer_with_every_slot_full_is_kept_and_not_sent(self):
        run = self.asked()
        self.full = True
        before = len(self.tools.prompts)
        run = self.engine.answer(run, "Use v2")
        self.assertEqual(len(self.tools.prompts), before)
        self.assertIn("A: Use v2", (self.kept() / "answers.md").read_text(encoding="utf-8"))
        self.assertEqual((run.status, bool(run.queued_at), running(self.engine), doing(run)), ("running", True, [], "waiting"))
        self.assertTrue(any(e["type"] == "answered" for e in self.engine.store.events(run)))

    def test_an_answer_with_a_free_slot_is_sent_at_once(self):
        run = self.engine.answer(self.asked(), "Use v2")
        self.assertEqual((run.queued_at, "Use v2" in self.tools.prompts[-1][1]), (0.0, True))

    def test_a_tick_with_a_free_slot_sends_the_answer_to_the_same_agent(self):
        run = self.asked()
        self.full = True
        run = self.engine.answer(run, "Use v2")
        self.full = False
        resume_answers(self.engine)
        self.assertTrue(any(a == (run.step_agent or run.agent) and "Use v2" in text for a, text in self.tools.prompts))
        self.assertEqual(self.engine.store.load(run.repo, run.key).queued_at, 0.0)

    def test_a_tick_with_no_free_slot_leaves_it_waiting(self):
        run = self.asked()
        self.full = True
        self.engine.answer(run, "Use v2")
        resume_answers(self.engine)
        self.assertTrue(self.engine.store.load(run.repo, run.key).queued_at)

    def test_a_gone_agent_starts_the_step_again(self):
        run = self.asked()
        self.full = True
        self.engine.answer(run, "Use v2")
        self.tools.statuses[run.step_agent or run.agent] = "gone"
        self.full = False
        resume_answers(self.engine)
        self.assertEqual(self.engine.store.load(run.repo, run.key).queued_at, 0.0)


    def queued(self):
        run = self.asked()
        self.full = True
        return self.engine.answer(run, "Use v2")

    def test_a_queued_run_can_be_dropped(self):
        run = self.engine.drop(self.queued(), "not needed")
        self.assertEqual((run.status, run.queued_at, run.queued_prompt), ("done", 0.0, ""))

    def test_a_queued_run_can_be_retried(self):
        run = self.engine.retry(self.queued())
        self.assertEqual((run.queued_at, run.queued_prompt), (0.0, ""))
        self.assertNotEqual(run.status, "done")

    def test_a_queued_run_cannot_be_passed(self):
        with self.assertRaises(KeyError):
            self.engine.accept(self.queued())

    def test_a_queued_run_that_stopped_keeps_no_mark(self):
        run = self.queued()
        run.status = "parked"
        self.engine.save(run)
        self.full = False
        self.engine.resume_answer(run)
        self.assertEqual(self.engine.store.load(run.repo, run.key).queued_at, 0.0)


class AnswerWiring(Case):
    def asked(self, key="DE-1"):
        run = self.engine.start("repo", key, self.root, "main", to_draft(), self.source)
        (self.engine.store.root / "runs" / f"repo--{key}").mkdir(exist_ok=True)
        (self.engine.store.root / "runs" / f"repo--{key}" / "ask.md").write_text("Ask: Which API?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        return self.engine.advance(run)

    def test_max_active_decides_whether_an_answer_waits(self):
        set_room(self.engine, {"max_active": 0})
        run = self.engine.answer(self.asked(), "Use v2")
        self.assertTrue(run.queued_at)
        set_room(self.engine, {"max_active": 1})
        self.assertFalse(self.engine.full())

    def test_a_tick_with_max_active_0_leaves_the_answer_waiting(self):
        set_room(self.engine, {"max_active": 0})
        run = self.engine.answer(self.asked(), "Use v2")
        tick(self.engine, {"max_active": 0, "repos": {}})
        self.assertTrue(self.engine.store.load(run.repo, run.key).queued_at)

    def test_a_tick_with_a_slot_resumes_the_answer(self):
        set_room(self.engine, {"max_active": 0})
        run = self.engine.answer(self.asked(), "Use v2")
        tick(self.engine, {"max_active": 1, "repos": {}})
        self.assertEqual(self.engine.store.load(run.repo, run.key).queued_at, 0.0)

    def test_the_oldest_answer_resumes_first(self):
        set_room(self.engine, {"max_active": 0})
        first, second = self.asked("DE-1"), self.asked("DE-2")
        self.now += 1
        self.engine.answer(second, "two")
        self.now += 1
        self.engine.answer(first, "one")
        before = len(self.tools.prompts)
        self.engine.full = lambda: len(self.tools.prompts) > before
        resume_answers(self.engine)
        sent = self.tools.prompts[before:]
        self.assertEqual(len(sent), 1)
        self.assertIn("A person answered:\n\ntwo", sent[0][1])
        self.assertTrue(self.engine.store.load(first.repo, first.key).queued_at)


class StallMark(Case):
    def setUp(self):
        super().setUp()
        self.engine.stall_minutes = 5
        self.engine.quiet_minutes = 999

    def later(self, run, seconds):
        self.now += seconds
        return self.engine.advance(run)

    def stalls(self, run):
        return [e for e in self.engine.store.events(run) if e["type"] == "stalled"]

    def build(self):
        run = self.start()
        run.pipeline["steps"][0]["read_only"] = False
        return run

    def test_a_read_only_step_is_never_marked(self):
        run = self.start()
        run = self.later(self.later(run, 1), 5 * 60 + 1)
        self.assertEqual((run.stalled, self.stalls(run)), (False, []))

    def test_a_working_agent_with_no_commit_is_marked_once(self):
        run = self.build()
        self.tools.heads = ["one"]
        run = self.later(run, 1)
        run = self.later(run, 5 * 60 + 1)
        run = self.later(run, 60)
        self.assertEqual((run.status, run.stalled, doing(run), len(self.stalls(run))), ("running", True, "stalled", 1))

    def test_a_commit_clears_the_mark_and_a_second_stall_logs_again(self):
        run = self.build()
        run = self.later(run, 1)
        run = self.later(run, 5 * 60 + 1)
        self.assertTrue(run.stalled)
        self.tools.heads = ["two"]
        run = self.later(run, 1)
        self.assertFalse(run.stalled)
        run = self.later(run, 5 * 60 + 1)
        self.assertEqual((run.stalled, len(self.stalls(run))), (True, 2))

    def test_stall_minutes_is_a_whole_number_of_1_or_more(self):
        self.assertEqual(bad_liveness({"stall_minutes": 45}), "")
        for minutes in (0, -1, 1.5, "45", True):
            self.assertIn("stall_minutes", bad_liveness({"stall_minutes": minutes}))


if __name__ == "__main__":
    unittest.main()
