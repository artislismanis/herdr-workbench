import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop import launch, lead, profiles  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.engine_base import PROMPT_MINUTES  # noqa: E402
from workshop.features import ladder, note  # noqa: E402
from workshop.store import Store  # noqa: E402
from workshop.tools import ToolError  # noqa: E402
from fakes import Case, FakeSource, to_draft  # noqa: E402

RUNGS = ["medium", "high", "opus"]
URL = "https://github.com/o/r/pull/9"


class Ladder(Case):
    """A build and a check that sends it back. Each attempt of either costs `price`, against a budget of `limit`."""

    writes_notes = True

    def setUp(self):
        self.limit, self.price, self.stops = 0, 5.0, True
        super().setUp()
        spent = self.tools.spent
        self.tools.spent = lambda *window: {**spent(*window), "usd": self.price}

    def fresh_engine(self):
        return Engine(self.tools, Store(self.root / "state"), lambda run: self.source, self.throttle, lambda: self.now, budget_for=lambda run: self.limit, budget_stops=lambda run: self.stops)

    def begin(self, model="sonnet", effort="medium", rungs=RUNGS, build="implement", fresh=True, rounds=5, restart=False, **extra):
        steps = [
            {"id": build, "kind": "agent", "prompt": "implement.md", "fresh": fresh, "model": model, "effort": effort, **extra},
            {"id": "check", "kind": "agent", "prompt": "implement.md", "fresh": True, "read_only": True, "verdict": ["PASS", "CHANGES_NEEDED"], "then": {"CHANGES_NEEDED": {"goto": build, "max": rounds}}},
        ]
        return self.engine.start("repo", "DE-1", self.root, "main", {"name": "x", "steps": steps}, self.source, ladder=rungs, restart=restart)

    def agent(self, run):
        return run.step_agent or run.agent

    def built(self, run):
        (self.kept() / "premise.md").write_text(f"PREMISE: cause {len(self.tools.prompts)}\n", encoding="utf-8")  # no diagnostic round
        self.tools.replies = ["DIFFERENT | another cause"]
        return self.finish_agent(run, self.agent(run), run.current["id"])

    def checked(self, run, verdict="CHANGES_NEEDED"):
        return self.finish_agent(run, self.agent(run), "check", f"VERDICT: {verdict}\n")

    def again(self, run):
        """The build ends and the check sends it back."""
        return self.checked(self.built(run))

    def on(self, run):
        return self.tools.models[self.agent(run)], self.tools.efforts[self.agent(run)]

    def ups(self, run):
        return [(e["step"], e["rung"], e["model"], e["effort"], e["by"]) for e in self.engine.store.events(run) if e["type"] == "stepped_up"]

    def test_each_send_back_takes_the_next_rung_and_the_top_one_stays(self):
        run = self.begin()
        seen = [self.on(run)]
        for _ in range(3):
            run = self.again(run)
            seen.append(self.on(run))
        self.assertEqual(seen, [("sonnet", "medium"), ("sonnet", "high"), ("opus", "high"), ("opus", "high")])
        self.assertEqual(self.ups(run), [("implement", 2, "sonnet", "high", "check"), ("implement", 3, "opus", "high", "check")])

    def test_a_resume_gets_the_rung_from_the_local_settings(self):
        run = self.again(self.again(self.begin()))
        self.fresh_engine()._keep(run, run.current, False)
        self.assertEqual(self.tools.kept[-1][1:4], ("opus", "", "high"))

    def test_a_step_starts_from_where_its_cell_puts_it(self):
        for model, effort, rungs, wanted in (("sonnet", "high", RUNGS, [("opus", "high")]), ("opus", "medium", ["medium", "high"], [("opus", "high"), ("opus", "high")]), ("claude-sonnet-5-6", "medium", ["opus"], [("opus", "medium")]), ("opusplan", "medium", ["high", "fable"], [("opusplan", "high"), ("opusplan", "high")])):
            with self.subTest(model=model, effort=effort):
                self.setUp()
                run = self.begin(model, effort, rungs)
                for expected in wanted:
                    run = self.again(run)
                    self.assertEqual(self.on(run), expected)

    def test_a_run_with_no_ladder_and_a_first_attempt_stay_on_their_cell(self):
        run = self.again(self.begin(rungs=None))
        self.assertEqual((self.on(run), run.rungs, self.ups(run)), (("sonnet", "medium"), {}, []))

    def test_a_step_that_drew_a_trial_arm_climbs_no_rung(self):
        run = self.begin()
        run.arms["implement"] = {"arm": "main"}
        run = self.again(run)
        self.assertEqual((self.on(run), self.ups(run)), (("sonnet", "medium"), []))

    def test_a_retry_steps_up_and_a_restart_of_a_gone_agent_does_not(self):
        run = self.begin()
        self.tools.statuses[self.agent(run)] = "gone"
        run = self.engine.advance(run)
        self.assertEqual(self.on(run), ("sonnet", "medium"))
        self.tools.statuses[self.agent(run)] = "gone"
        run = self.engine.retry(self.engine.advance(run))
        self.assertEqual((self.on(run), self.ups(run)), (("sonnet", "high"), [("implement", 2, "sonnet", "high", "retry")]))
        run = self.fresh_engine().advance(run)
        self.assertEqual(self.on(run), ("sonnet", "high"))
        run = self.engine.retry(self.park_gone(run))
        self.assertEqual(self.on(run), ("opus", "high"))

    def test_a_retry_with_a_note_starts_a_new_agent_on_the_rung(self):
        run = self.begin()
        self.tools.statuses[self.agent(run)] = "blocked"
        run = self.engine.advance(run)
        self.now += PROMPT_MINUTES * 60 + 1
        run = self.engine.advance(run)
        self.assertEqual(run.status, "parked")
        self.tools.statuses[self.agent(run)] = "idle"
        run = self.engine.retry(run, "Try the other file")
        self.assertEqual((self.on(run), [up[4] for up in self.ups(run)]), (("sonnet", "high"), ["retry"]))
        self.assertIn("answers.md", self.tools.prompts[-1][1])
        self.assertIn("Try the other file", (self.kept() / "answers.md").read_text(encoding="utf-8"))

    def test_an_answer_to_a_question_is_no_new_attempt(self):
        run = self.begin()
        (self.kept() / "ask.md").write_text("Ask: B?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        self.tools.statuses[self.agent(run)] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(run.status, "waiting")
        run = self.engine.retry(run, "Yes")
        self.assertEqual((run.status, self.on(run), self.ups(run)), ("running", ("sonnet", "medium"), []))

    def test_a_wait_for_a_usage_limit_is_no_new_attempt(self):
        run = self.begin()
        run = self.engine.advance(run)
        self.tools.resets, self.tools.statuses[self.agent(run)] = self.now + 3600, "idle"
        run = self.engine.advance(run)
        self.assertTrue(run.resumes_at)
        self.now = run.resumes_at + 1
        run = self.engine.advance(run)
        self.assertEqual((run.resumes_at, self.on(run), self.ups(run)), (0.0, ("sonnet", "medium"), []))

    def test_the_leads_resume_after_a_usage_limit_is_no_new_attempt(self):
        self.engine.acts, self.tools.resets = frozenset({"resume"}), self.now + 3600
        run = self.park_gone(self.begin())
        self.now = self.tools.resets + 3600
        run = lead.resume(self.engine, run)
        self.assertEqual((run.status, self.on(run), self.ups(run)), ("running", ("sonnet", "medium"), []))

    def test_a_start_that_failed_takes_one_rung_once_it_works(self):
        run = self.built(self.begin())
        self.tools.start_fails = True
        run = self.checked(run)
        self.assertEqual((run.status, self.ups(run)), ("parked", []))
        self.tools.start_fails = False
        run = self.engine.retry(run)
        self.assertEqual((self.on(run), [up[1] for up in self.ups(run)]), (("sonnet", "high"), [2]))

    def test_start_restart_begins_at_the_cells_effort(self):
        run = self.park_gone(self.again(self.begin()))
        run = self.begin(restart=True)
        self.assertEqual(self.on(run), ("sonnet", "medium"))

    def test_your_send_back_climbs_too(self):
        for how, by in ((lambda run: self.engine.retry(self.park_gone(run), to="implement", note="Again"), "check"), (lambda run: (run.guidance.append({"text": "Again", "read": False, "planned": False}), note.back_to_build(self.engine, run, None), self.engine.advance(run))[-1], "note")):
            with self.subTest(by=by):
                self.setUp()
                run = how(self.built(self.begin()))
                self.assertEqual((self.on(run), self.ups(run)), (("sonnet", "high"), [("implement", 2, "sonnet", "high", by)]))

    def test_a_rework_you_agreed_in_self_review_climbs(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, ladder=["xhigh"])
        for step, verdict in (("tasks", "READY"), ("implement", ""), ("ai-review", "PASS")):
            run = self.finish_agent(run, self.agent(run), step, f"VERDICT: {verdict}\n")
        (self.kept() / "rework.md").write_text("Rename x to y.", encoding="utf-8")
        run = self.engine.rework(run)
        self.assertEqual([(up[3], up[4]) for up in self.ups(run)], [("xhigh", "self-review")])

    def test_a_kept_agent_is_replaced_to_take_a_rung(self):
        run = self.begin(build="fix-ci", fresh=False)
        closed = len(self.tools.closed)
        run = self.again(run)
        self.assertEqual((self.on(run), len(self.tools.closed) > closed), (("sonnet", "high"), True))
        self.assertIn("This step ran before, in another session", self.tools.prompts[-1][1])
        run = self.again(run)
        self.assertEqual(self.on(run), ("opus", "high"))

    def test_a_rung_that_does_not_fit_stops_the_run_before_the_build(self):
        for carry_on in (lambda run: self.engine.accept(run), lambda run: self.engine.retry(run), lambda run: self.engine.retry(run, "Go on")):
            with self.subTest():
                self.setUp()
                self.limit = 11
                run = self.built(self.begin())
                prompted = len(self.tools.prompts)
                run = self.checked(run)
                self.assertEqual((run.status, run.current["id"], run.over_budget, self.ups(run)), ("waiting", "implement", True, []))
                self.assertEqual(run.reason, "It has spent $10.00 of its $11.00 budget, and implement on rung 2, sonnet at high, about $5.00 more, does not fit: implement $5.00, check $5.00.")
                self.assertEqual((len(self.tools.prompts), self.source.moves[-1]), (prompted, "blocked"))
                run = carry_on(run)
                self.assertEqual((run.status, self.on(run), [up[1] for up in self.ups(run)]), ("running", ("sonnet", "high"), [2]))

    def test_a_larger_model_is_costed_at_its_price(self):
        for limit, status in ((19, "waiting"), (21, "running")):
            with self.subTest(limit=limit):
                self.setUp()
                self.limit = limit
                run = self.again(self.begin("sonnet", "high", ["opus"]))
                self.assertEqual(run.status, status)

    def test_where_the_budget_does_not_stop_a_rung_that_does_not_fit_is_left(self):
        self.limit, self.stops = 11, False
        run = self.again(self.begin())
        self.assertEqual((run.status, self.on(run), self.ups(run)), ("running", ("sonnet", "medium"), []))

    def test_stats_say_which_rungs_fixed_it(self):
        run = self.again(self.again(self.begin()))
        events = self.engine.store.events(run)
        self.assertEqual(ladder.stats_figures(events), {"ladder_rungs": {"2": {"taken": 1, "fixed": 0, "open": 0}, "3": {"taken": 1, "fixed": 0, "open": 1}}})
        run = self.checked(self.built(run), "PASS")
        self.assertEqual(ladder.stats_lines(self.engine.store.events(run)), ["Effort ladder, by rung:", "  rung 2: taken 1, fixed 0, open 0", "  rung 3: taken 1, fixed 1, open 0"])

    def test_stats_count_a_cap_as_not_fixed_and_a_retried_build_as_fixed_once_it_ends(self):
        run = self.again(self.again(self.begin(rounds=1)))
        self.assertEqual((run.status, ladder.figures(self.engine.store.events(run))), ("parked", {"2": {"taken": 1, "fixed": 0, "open": 0}}))
        self.setUp()
        run = self.built(self.engine.retry(self.park_gone(self.begin())))
        self.assertEqual(ladder.figures(self.engine.store.events(run))["2"], {"taken": 1, "fixed": 1, "open": 0})
        self.assertEqual(ladder.stats_lines([]), [])


class ShippedLadders(unittest.TestCase):
    def test_each_cell_climbs_from_its_builders_model(self):
        for name, cell in profiles.shipped().items():
            with self.subTest(name):
                model = cell.get("step", {}).get("implement", {}).get("model", "sonnet")
                self.assertEqual(cell["ladder"], RUNGS if model == "sonnet" else ["medium", "high"])


class FixLadder(Case):
    def setUp(self):
        super().setUp()
        self.cfg = {"repos": {"repo": {"path": str(self.root)}}}
        self.tools.closes = lambda url: {"7": []}
        source = FakeSource()
        source.labels, source.body = lambda key: ["size-s", "risk-low"], lambda key: ""
        self.ticket = source
        source.details = lambda key: {"baseRefName": "main"}
        for name, value in (("repo_of", ("repo", "9")), ("make_source", source), ("CiSource", source)):
            patch = mock.patch(f"workshop.launch.{name}", return_value=value)
            patch.start()
            self.addCleanup(patch.stop)

    def fix(self):
        return launch.fix_ladder(self.engine, self.cfg, "repo", URL)

    def test_a_ci_fix_takes_the_ladder_and_budget_of_its_tickets_cell(self):
        with mock.patch.object(Engine, "advance", lambda engine, run: run):
            run = launch.begin_fix_ci(self.engine, self.cfg, URL)
        self.assertEqual((run.ladder, run.cell_usd, run.cell), (RUNGS, 5, ""))
        self.ticket.body = lambda key: "profile-floor: L-low"
        self.assertEqual(self.fix(), (["medium", "high"], 20))

    def test_a_pr_with_no_ladder_to_take_gets_no_budget_either(self):
        self.cfg["repos"]["repo"]["profiles"] = {"S-low": {"max_usd": 3}}
        self.assertEqual(self.fix(), ([], 0.0))
        del self.cfg["repos"]["repo"]["profiles"]
        self.cfg["repos"]["repo"]["pipeline"] = "ticket"
        self.assertEqual(self.fix(), ([], 0.0))
        del self.cfg["repos"]["repo"]["pipeline"]
        self.tools.closes = lambda url: {}
        self.assertEqual(self.fix(), ([], 0.0))
        self.tools.closes = mock.Mock(side_effect=ToolError("offline"))
        with mock.patch("sys.stderr"):
            self.assertEqual(self.fix(), ([], 0.0))


if __name__ == "__main__":
    unittest.main()
