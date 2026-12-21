import isolation  # noqa: F401
import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import __main__ as cli  # noqa: E402
from workshop.doctor import pipelines, prompts  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.share import build  # noqa: E402
from workshop.sources import PrepareSource  # noqa: E402
from workshop.stats import stats  # noqa: E402
from workshop.store import Store  # noqa: E402
from fakes import FakeThrottle, FakeTickets, FakeTools  # noqa: E402
from test_launch import Sized  # noqa: E402
from test_share import ev, spread  # noqa: E402

STAGED = "prepare-staged"
TOPICS = {
    "explore": ("Storage of uploads", "Where do uploaded files live once they are scanned?"),
    "settled": ("Naming of buckets", "Which prefix does each bucket take?"),
    "light": ("Retries on upload", "How many times does a failed upload try again?"),
}
DESIGN = "### How\n\nLike so.\n\nHANDOFF: 9 | Do the rest.\nESTIMATE: Small\nPR: One\nPR: Two\nQUEUE: 1\nVERDICT: READY\n"


def outline(*depths):
    """An outline report with one sub-topic per depth, in the order given."""
    return "".join(f"TOPIC: {depth} | {TOPICS[depth][0]} | {TOPICS[depth][1]}\n" for depth in depths) + "\nVERDICT: READY\n"


def sub_steps(*depths):
    """The step id the plan gives each sub-topic that gets a step: its depth and its place in the outline, from 1."""
    return [f"{depth}-{n}" for n, depth in enumerate(depths, 1) if depth != "settled"]


class Staged(unittest.TestCase):
    """A staged prepare run on the real engine, with the agents and the ticket faked."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.tools, self.ticket = FakeTools(self.root), FakeTickets()
        self.calls = []
        self.ticket.forward = lambda key, move: self.calls.append(("forward", key, move))
        self.ticket.hand_on = lambda key, target, what: self.calls.append(("hand_on", key, target, what))
        self.ticket.add_part = lambda original, blocker, title, body: self.calls.append(("add_part", blocker, title, body)) or "8"
        self.ticket.attach = lambda key, name, text: self.calls.append(("attach", key, name))
        self.source = PrepareSource(self.ticket, {})
        self.source.set_estimate = lambda key, value: self.calls.append(("estimate", key, value))
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: self.source, FakeThrottle(), clock=lambda: 1000.0)

    def start(self):
        pipeline = load(STAGED)
        steps = pipeline["steps"]
        until = max(i for i, step in enumerate(steps) if step.get("stage") == steps[0].get("stage")) + 1  # as `workshop prepare` sets it for a new ticket
        return self.engine.start("r", "prep-7", self.root, "main", pipeline, self.source, preparing=True, at=0, until=until)

    def agree(self, run, name, text):
        (self.engine.store.files(run) / f"{name}.md").write_text(text)
        self.tools.statuses[run.step_agent] = "idle"
        return self.engine.advance(run)

    def written(self):
        return (self.ticket.text, self.ticket.tags, self.ticket.reports, self.ticket.moves, self.calls)

    def through_outline(self, *depths):
        run = self.start()
        self.assertEqual(run.current["id"], "outline")
        return self.agree(run, "outline", outline(*depths))

    def through_sub_topics(self, run, depths):
        """Agrees each sub-topic step in turn. Returns the run and the ids and prompts of the steps it agreed."""
        seen = []
        while run.status == "running" and run.current["id"] != "join" and len(seen) < 5:
            seen.append((run.current["id"], run.current.get("interactive"), self.tools.prompts[-1][1]))
            run = self.agree(run, run.current["id"], f"### {run.current['id']}\n\nAgreed.\n\nVERDICT: READY\n")
        return run, seen

    def test_one_settled_one_light_and_one_explore_start_one_talk_and_one_draft(self):
        depths = ("explore", "settled", "light")
        run, seen = self.through_sub_topics(self.through_outline(*depths), depths)
        self.assertEqual([step for step, _, _ in seen], ["explore-1", "light-3"])
        self.assertTrue(all(interactive for _, interactive, _ in seen))

    def test_after_the_two_sub_topic_steps_the_join_starts_with_all_three(self):
        depths = ("explore", "settled", "light")
        run, _ = self.through_sub_topics(self.through_outline(*depths), depths)
        self.assertEqual((run.status, run.current["id"]), ("running", "join"))
        prompt = self.tools.prompts[-1][1]
        for depth, (title, _) in TOPICS.items():
            self.assertIn(title, prompt)
            self.assertIn(depth, prompt)

    def test_the_sub_topic_steps_run_in_outline_order_each_with_its_own_topic(self):
        for depths in (("explore", "settled", "light"), ("light", "explore", "settled")):
            with self.subTest(depths):
                self.setUp()
                run, seen = self.through_sub_topics(self.through_outline(*depths), depths)
                self.assertEqual([step for step, _, _ in seen], sub_steps(*depths))
                for (step, _, prompt) in seen:
                    title, question = TOPICS[step.split("-")[0]]
                    self.assertIn(title, prompt, step)
                    self.assertIn(question, prompt, step)

    def test_the_join_prompt_holds_the_path_of_each_sub_topic_report(self):
        depths = ("explore", "settled", "light")
        run, _ = self.through_sub_topics(self.through_outline(*depths), depths)
        files = self.engine.store.files(run)
        for step in sub_steps(*depths):
            self.assertIn(str(files / f"{step}.md"), self.tools.prompts[-1][1])

    def test_the_outline_and_sub_topic_steps_leave_the_ticket_as_it_was(self):
        depths = ("explore", "settled", "light")
        run = self.through_outline(*depths)
        self.assertEqual(self.written(), ("Body", [], [], [], []))
        run, seen = self.through_sub_topics(run, depths)
        self.assertEqual(len(seen), 2)
        self.assertEqual((run.status, run.current["id"]), ("running", "join"))
        self.assertEqual(self.written(), ("Body", [], [], [], []))

    def test_the_yes_in_the_join_writes_what_the_yes_in_a_design_talk_does(self):
        self.ticket.label = "ai"
        talked = self.agree(self.engine.start("r", "prep-7", self.root, "main", load("prepare-medium"), self.source, preparing=True, until=1), "grill-plan", DESIGN)
        expected = (self.written(), talked.status, talked.landed_as)
        self.setUp()
        self.ticket.label = "ai"
        depths = ("explore", "settled", "light")
        run, _ = self.through_sub_topics(self.through_outline(*depths), depths)
        run = self.agree(run, "join", DESIGN)
        self.assertEqual((self.written(), run.status, run.landed_as), expected)
        self.assertTrue(self.ticket.text.startswith("## Design\n\n### How"))
        self.assertIn("designed", self.ticket.tags)
        self.assertTrue({call[0] for call in self.calls} >= {"forward", "hand_on", "add_part"})

    def test_a_run_stopped_in_a_sub_topic_resumes_there_and_runs_each_once(self):
        depths = ("explore", "settled", "light")
        run = self.start()
        self.tools.start_fails = True  # stops the run straight after the yes in the outline
        run = self.agree(run, "outline", outline(*depths))
        self.assertEqual(run.status, "parked")
        self.tools.start_fails = False
        run = self.engine.resume(self.engine.store.load("r", "prep-7"))
        self.assertEqual((run.status, run.current["id"]), ("running", "explore-1"))
        run = self.agree(run, "explore-1", "### Explore\n\nAgreed.\n\nVERDICT: READY\n")
        self.assertEqual(run.current["id"], "light-3")
        self.tools.statuses[run.step_agent] = "gone"
        run = self.engine.advance(run)
        self.assertEqual(run.status, "parked")
        run = self.engine.resume(self.engine.store.load("r", "prep-7"))
        self.assertEqual((run.status, run.current["id"]), ("running", "light-3"))
        run = self.agree(run, "light-3", "### Light\n\nAgreed.\n\nVERDICT: READY\n")
        self.assertEqual((run.status, run.current["id"]), ("running", "join"))
        self.assertEqual(self.written(), ("Body", [], [], [], []))


class StagedByLaunch(Sized):
    STAGED_CFG = {"repos": {"r": {"path": "/x", "prepare_pipeline": STAGED}}}

    def begin(self, cfg, size="", risk=""):
        with contextlib.redirect_stdout(io.StringIO()):
            return cli.begin_prepare(self.engine, cfg, "r/7", size, risk)

    def started(self):
        call = self.engine.start.call_args
        return [step["id"] for step in call.args[4]["steps"][call.kwargs["at"] : call.kwargs["until"]]]

    def test_a_new_l_ticket_and_a_high_risk_m_one_start_the_outline(self):
        for size, risk in (("L", ""), ("L", "high"), ("M", "high"), ("", "")):
            with self.subTest((size, risk)):
                self.engine.start.reset_mock()
                self.begin(self.STAGED_CFG, size, risk)
                self.assertEqual(self.engine.start.call_args.args[4]["name"], STAGED)
                self.assertEqual(self.started()[:1], ["outline"])

    def test_an_m_ticket_at_low_risk_keeps_its_own_talk(self):
        self.begin(self.STAGED_CFG, "M")
        self.assertEqual(self.started(), ["grill-plan"])

    def test_a_designed_ticket_of_any_size_starts_the_queue(self):
        for labels in (["designed"], ["designed", "size-s"], ["designed", "size-m"], ["designed", "size-l"], ["planned", "designed"]):
            with self.subTest(labels):
                self.engine.start.reset_mock()
                self.inner.labels.return_value = labels
                self.begin(self.STAGED_CFG)
                self.assertEqual(self.started(), ["queue"])

    def test_a_repo_without_the_setting_starts_requirements_for_a_new_l_ticket(self):
        self.begin({"repos": {"r": {"path": "/x"}}}, "L")
        self.assertEqual(self.engine.start.call_args.args[4]["name"], "prepare")
        self.assertEqual(self.started(), ["requirements"])


def sized(key, size):
    return {"type": "sized", "repo": "a", "key": f"prep-{key}", "size": size}


def spent(key, step, usd):
    return {"type": "spent", "repo": "a", "key": key, "step": step, "turns": 2, "tokens_in": 100, "tokens_out": 10, "minutes": 1.0, "usd": usd}


class StagedInStats(unittest.TestCase):
    def block(self, events):
        lines = stats(events).splitlines()
        start = lines.index("Prepare cost by size:") + 1
        return [line.strip() for line in lines[start : start + next((n for n, line in enumerate(lines[start:]) if not line.startswith("  ")), len(lines))]]

    def test_staged_tickets_have_their_own_line_in_prepare_cost_by_size(self):
        events = [
            sized("1", "L"), spent("prep-1", "requirements", 4.0), spent("prep-1", "design", 4.0),
            sized("2", "L"), spent("prep-2", "outline", 1.0), spent("prep-2", "explore-1", 3.0), spent("prep-2", "light-3", 1.0), spent("prep-2", "join", 1.0),
            sized("3", "M"), spent("prep-3", "draft-plan", 1.0),
        ]
        self.assertCountEqual(self.block(events), [
            "M, drafted: 1 tickets, $1.00 each, 0 with tasks BLOCKED",
            "L: 1 tickets, $8.00 each, 0 with tasks BLOCKED",
            "L, staged: 1 tickets, $6.00 each, 0 with tasks BLOCKED",
        ])

    def test_the_export_gives_staged_tickets_their_own_style(self):
        def prepared(key, size, usd, hours, steps):
            return [
                ev("sized", 3, 10, key=f"prep-{key}", size=size, by="you", suggested=""),
                *(ev("spent", 3, 10, key=f"prep-{key}", step=step, turns=1, tokens_in=1, tokens_out=1, minutes=1.0, usd=usd) for step in steps),
                ev("signed_off", 3, 10 + hours, key=f"prep-{key}", step=steps[-1], section="Design"),
            ]

        log = [*prepared("1", "L", 2.0, 1, ["outline", "explore-1", "light-3", "join"]), *prepared("2", "L", 4.0, 2, ["requirements", "design"])]
        rows = build(log, "", "2026-12-20", None, None)["prepare"]
        found = {(p["size"], p["style"]): p for p in rows}
        self.assertEqual((found["L", "staged"]["cost_usd"], found["L", "staged"]["minutes"]), (spread(8.0), spread(60.0)))
        self.assertEqual((found["L", "talked"]["cost_usd"], found["L", "talked"]["minutes"]), (spread(8.0), spread(120.0)))
        self.assertEqual({p["style"] for p in rows}, {"talked", "drafted", "staged"})


class StagedInDoctor(unittest.TestCase):
    def test_doctor_accepts_a_repo_set_to_the_staged_pipeline(self):
        tmp = Path(tempfile.mkdtemp())
        with mock.patch.dict(os.environ, {"WORKSHOP_REPOS": str(tmp / "repos"), "WORKSHOP_PROMPTS": str(tmp / "mine")}):
            found, loaded = pipelines("r", tmp / "r", [STAGED])
            self.assertEqual((found.ok, found.detail, len(loaded)), (True, "", 1))
            self.assertTrue(prompts("r", tmp / "r", loaded).ok)


if __name__ == "__main__":
    unittest.main()
