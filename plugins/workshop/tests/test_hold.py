"""`workshop hold` and open questions keep the tick off a stopped run: features/hold.md."""

import isolation  # noqa: F401
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_asks  # noqa: E402
import test_focus  # noqa: E402
import test_lead  # noqa: E402
from cli_patch import cli_patch  # noqa: E402
from fakes import Case, stacked_on_a_conflict, to_draft  # noqa: E402
from workshop import lead, tick  # noqa: E402
from workshop.features import asks, hold  # noqa: E402
from workshop.launch import set_room, state_root  # noqa: E402

ASK = "Ask: Which API?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n"


class Commands(unittest.TestCase):
    setUp = test_asks.Listed.setUp
    save, run_main = test_asks.Listed.save, test_asks.Listed.run_main

    def test_each_form(self):
        self.save("1")
        self.save("2", status="running")
        for argv, code, said in (
            (("hold", "r/2", "why"), 1, "isn't stopped"),
            (("hold", "r/1", " "), 1, "Say why"),
            (("hold", "off", "r/1"), 1, "has no hold"),
            (("hold", "r/1", "Design", "is open"), 0, "on hold: Design is open"),
            (("hold", "off", "1"), 0, "off hold"),
        ):
            with self.subTest(argv=argv):
                got, out, err = self.run_main(*argv)
                self.assertEqual(got, code, err)
                self.assertIn(said, out + err)
        self.assertEqual(self.store.load("r", "1").hold_reason, "")

    def test_status_and_explain_give_the_reason(self):
        self.save("1")
        self.run_main("hold", "r/1", "Design is open")
        for argv in (("status",), ("explain", "r/1")):
            with self.subTest(argv=argv):
                self.assertIn("On hold: Design is open", self.run_main(*argv)[1])
        for argv in (("status", "--json"), ("explain", "--json", "r/1")):
            with self.subTest(argv=argv):
                found = json.loads(self.run_main(*argv)[1])
                self.assertEqual(found.get("runs", [found])[0]["hold_reason"], "Design is open")


class Ticks(Case):
    claude = test_lead.Lead.claude

    def setUp(self):
        super().setUp()
        self.calls, self.tagged, self.reply = [], [], {"retry": True, "why": "It looks passing.", "answer": "", "suggest": "Yours."}
        self.tools.claude = self.claude

    def question_on(self, run):
        card = {"ask": "Go on?", "why_now": [], "options": [], "picked": None, "why": "", "holds_up": f"{run.repo}/{run.key}."}
        self.engine.store.write(asks.STATE, {"rows": {"lead|1|x": {"number": 1, "since": "2026-01-01T00:00:00Z", "card": card}}})

    def held(self, run):
        hold.hold(self.engine, ["hold", run.key, "Design is open"])

    def plain(self):
        return self.park_gone(self.start())

    def waiting(self):
        run = self.start()
        (self.kept() / "ask.md").write_text(ASK, encoding="utf-8")
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        return self.engine.advance(run)

    def load(self, run):
        return self.engine.store.load(run.repo, run.key)

    def test_a_tick_leaves_the_stop_until_the_question_or_hold_ends(self):
        for way in ("question", "hold"):
            for stop in ("plain", "waiting"):
                with self.subTest(way=way, stop=stop):
                    self.setUp()
                    start, end = {
                        "question": (self.question_on, lambda run: asks.drop(self.engine, "1")),
                        "hold": (self.held, lambda run: hold.hold(self.engine, ["hold", "off", run.key])),
                    }[way]
                    run = getattr(self, stop)()
                    start(run)
                    tick.ask_lead(self.engine, {})
                    self.assertEqual((self.load(run).status, self.calls), (run.status, []))
                    self.assertFalse((self.engine.store.files(run) / lead.LEAD).exists())
                    end(run)
                    tick.ask_lead(self.engine, {})
                    self.assertEqual(len(self.calls), 1)

    def test_one_that_comes_after_the_look_still_stops_it(self):
        for way in ("question_on", "held"):
            for stop in ("plain", "waiting"):
                with self.subTest(way=way, stop=stop):
                    self.setUp()
                    run = getattr(self, stop)()
                    found = tick.consult_lead(self.engine, {})
                    getattr(self, way)(run)
                    tick.ask_lead(self.engine, {}, found)
                    self.assertEqual(self.load(run).status, run.status)
                    self.assertFalse((self.engine.store.files(run) / lead.LEAD).exists())

    def test_a_conflict_below_leaves_the_stop(self):
        for way in ("question_on", "held"):
            for stop in ("plain", "waiting"):
                with self.subTest(way=way, stop=stop):
                    self.setUp()
                    run = getattr(self, stop)()
                    getattr(self, way)(run)
                    held = self.load(run).hold_reason
                    stacked_on_a_conflict(self, run)
                    tick.restack_all(self.engine)
                    found = self.load(run)
                    self.assertEqual((found.status, found.reason, found.hold_reason), (run.status, run.reason, held))

    def test_a_clean_move_keeps_the_hold(self):
        run = self.plain()
        self.held(run)
        stacked_on_a_conflict(self, run)
        self.tools.conflict = False
        tick.restack_all(self.engine)
        found = self.load(run)
        self.assertEqual((found.status, found.hold_reason, found.below_head), ("parked", "Design is open", "new"))

    def test_resume_leaves_it_too(self):
        for way in ("question_on", "held"):
            with self.subTest(way=way):
                self.setUp()
                run = self.plain()
                getattr(self, way)(run)
                with mock.patch.object(lead, "resume_at", return_value=1.0):
                    lead.resume(self.engine, self.load(run))
                self.assertEqual(self.load(run).status, "parked")
                self.assertFalse((self.engine.store.files(run) / lead.LEAD).exists())

    def test_a_held_run_is_not_carried_on_from_its_pane(self):
        run = self.start()
        self.engine._park(run, f"Agent {run.agent} is waiting for an answer in its pane.", "question")
        self.engine.save(run)
        self.held(run)
        self.tools.statuses[run.agent] = "idle"
        self.assertEqual(self.engine.answered_prompt(self.load(run)).status, "parked")
        hold.hold(self.engine, ["hold", "off", run.key])
        self.engine.answered_prompt(self.load(run))
        self.assertEqual([e["type"] for e in self.engine.store.history() if e["type"] == "unparked"], ["unparked"])

    def test_a_held_run_is_not_carried_on_once_its_question_goes(self):
        run = self.waiting()
        self.held(run)
        (self.kept() / "ask.md").unlink()
        tick.advance_all(self.engine)
        found = self.load(run)
        self.assertEqual((found.status, found.hold_reason), ("waiting", "Design is open"))
        hold.hold(self.engine, ["hold", "off", run.key])
        tick.advance_all(self.engine)
        self.assertEqual([e["where"] for e in self.engine.store.history() if e["type"] == "answered"], ["pane"])

    def test_an_act_that_sets_it_going_ends_the_hold(self):
        run = self.plain()
        self.held(run)
        run = self.engine.retry(self.load(run))
        self.assertEqual(self.load(run).hold_reason, "")
        run = self.park_gone(run)
        tick.ask_lead(self.engine, {})
        self.assertEqual(len([prompt for prompt in self.calls if prompt.startswith(lead.STOPPED[:60])]), 1)

    def test_a_held_run_takes_no_slot(self):
        run = self.plain()
        self.held(run)
        source = mock.Mock(spec=["ready", "guard", "body"], **{"ready.return_value": ["DE-2"], "guard.return_value": "", "body.return_value": ""})
        cfg = {"max_active": 1, "repos": {"repo": {"path": "/x"}}}
        set_room(self.engine, cfg)
        state_root().mkdir(parents=True, exist_ok=True)
        with cli_patch("make_source", return_value=source), cli_patch("begin") as begin, contextlib.redirect_stdout(io.StringIO()):
            tick.start_ready(self.engine, cfg)
        self.assertEqual([call.args[3] for call in begin.call_args_list], ["DE-2"])


class Focus(test_focus.World):
    def test_only_a_plain_stop_is_the_leads_to_retry(self):
        for key, reason in (("1", ""), ("2", "Design is open"), ("3", "")):
            self.run_(key, status="parked", hold_reason=reason)
            self.event("parked", 60, key=key)
        card = {"ask": "Go on?", "why_now": [], "options": [], "picked": None, "why": "", "holds_up": "r/3."}
        self.store.write(asks.STATE, {"rows": {"lead|1|x": {"number": 1, "since": "2026-01-01T00:00:00Z", "card": card}}})
        said = [line["text"].split()[0] for line in self.lines() if line["check"] == "stopped"]
        self.assertEqual(said, ["r/1"])


if __name__ == "__main__":
    unittest.main()
