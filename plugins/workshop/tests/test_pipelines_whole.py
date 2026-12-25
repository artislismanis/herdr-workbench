"""Each shipped pipeline runs to `finished` on a real engine, with stand-in agents."""

import isolation  # noqa: F401
import json
import random
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop.engine import CI_SETTLE, Engine  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.sources import PrepareSource  # noqa: E402
from workshop.store import Run, Store  # noqa: E402
from fakes import FakeSource, FakeThrottle, FakeTools, FakeWorkItems  # noqa: E402

SHIPPED = Path(__file__).resolve().parents[1] / "pipelines"
PR = "https://example.test/pr/1"
PREPARE = {"preparing": True}
FIX = {"fixing": True, "pr": PR}

WHOLE = {
    "analysis": {},
    "fix-ci": FIX,
    "fix-conflict": FIX,
    "gated": {},
    "large": PREPARE,
    "medium": PREPARE,
    "prepare": PREPARE,
    "prepare-draft": PREPARE,
    "prepare-medium": PREPARE,
    "prepare-staged": PREPARE,
    "reply": {"replying": True, "pr": PR},
    "review": {"pr": PR},
    "second-ai-review": {"pr": PR, "independent": True},
    "second-check": {"pr": PR, "check_of": "DE-0", "commit": "one"},
    "small": PREPARE,
    "sweep-backlog": {"sweeping": "backlog"},
    "sweep-deps": {"sweeping": "deps"},
    "sweep-docs": {"sweeping": "docs"},
    "sweep-learn": {"sweeping": "learn"},
    "sweep-logs": {"sweeping": "logs"},
    "ticket": {},
    "ticket-solo": {},
}
# Give each a reason: the test that runs it whole, or why none can.
EXCEPTIONS: dict[str, str] = {}

CRITERIA = "## Acceptance criteria\n\n| Criterion | Status | Evidence |\n|---|---|---|\n| It works | pass | `a.py:1` |\n"

# Each step reads its own parts of this one report.
REPORT = """Ask: Is this right?
Why now: It waits.
Option 1: Yes. Done.
Recommendation: 1, as it is done.

QUEUE: hold
TOPIC: settled | The one topic | Is it settled?

{criteria}
## Findings

{findings}## Not tested

Nothing.

VERDICT: {verdict}
"""
# These verdicts replace the first one, so the run can finish every step.
VERDICTS = {"reply": "REWORK", "second-ai-review": "CHANGES_NEEDED"}
BLOCKING = "### F1 blocking: the total is wrong\n\nReached by: an empty basket.\nCosts: the order.\nCaused by: a.py:1\n\n"


def listing_faults(files, run_here, exceptions):
    """What's wrong with the two lists against the pipeline files, one line each."""
    return sorted(
        [f"{name} is neither run whole nor an exception" for name in set(files) - set(run_here) - set(exceptions)]
        + [f"{name} is listed and names no file" for name in (set(run_here) | set(exceptions)) - set(files)]
        + [f"{name} is an exception and is run here" for name in set(run_here) & set(exceptions)]
        + [f"{name} is an exception with no reason" for name, why in exceptions.items() if not why.strip()]
    )


class Whole(unittest.TestCase):
    def run_whole(self, name, how):
        """The finished run, the steps it did and its events."""
        root = Path(tempfile.mkdtemp())
        tools, now = FakeTools(root), [1000.0]
        source = FakeWorkItems() if how.get("preparing") else FakeSource()
        if how.get("preparing"):
            source = PrepareSource(source, {})
        engine = Engine(tools, Store(root / "state"), lambda run: source, FakeThrottle(), clock=lambda: now[0])
        if "check_of" in how:
            engine.store.save(Run(repo="r", key="DE-0", repo_path=str(root), base="main", pipeline=load("ticket"), branch="workshop/de-0"))
        commands = {"qa": "make test", "logs": "make logs"}
        run = engine.advance(engine.start("r", "DE-1", root, "main", load(name), source, commands=commands, **how))
        for _ in range(3 * len(run.pipeline["steps"])):
            if run.stands == "wait":
                run = engine.approve(run)
            elif run.stands == "working" and run.current:
                self.stand_in(engine, run)
                now[0] += CI_SETTLE + 1
                run = engine.advance(run)
            else:
                break
        events = engine.store.events(run)
        done = []
        for e in events:
            if e["type"] == "step" and e.get("state") == "done" and e.get("verdict") != "SKIPPED":
                done.append(e["step"])
            elif e["type"] == "intervened" and e["step"] == "decide":  # the gate of a sweep logs no `step` event
                done.append("decide")
        return run, done, events

    def stand_in(self, engine, run):
        """Does what the current step waits on."""
        step, tools, files = run.current, engine.tools, engine.store.files(run)
        if step["kind"] == "agent":
            verdict = VERDICTS.get(step["id"], step.get("verdict", [""])[0])
            engine._report(run, step).write_text(REPORT.format(verdict=verdict, criteria=CRITERIA, findings=BLOCKING if verdict == "CHANGES_NEEDED" else ""), encoding="utf-8")
            if step.get("proposes"):
                (files / "proposals.json").write_text(json.dumps([{"action": "skip"}]), encoding="utf-8")
            if step["id"] == "pr-text":
                (files / "pr.md").write_text(f"DE-1: A title\n\nWhat changed.\n\n{CRITERIA}\n## How to revert\n\nRevert the squash commit.\n", encoding="utf-8")
            tools.statuses[run.step_agent or run.agent] = "idle"
        elif step["kind"] == "command":
            engine._report(run, step).with_suffix(".exit").write_text("0", encoding="utf-8")
        elif step["kind"] == "ci":
            tools.ci = [{"name": "test", "state": "SUCCESS", "link": ""}]
        elif step["kind"] == "copilot":
            tools.copilot_reviewed = True

    def test_each_pipeline_runs_every_step_to_finished(self):
        for name, how in WHOLE.items():
            with self.subTest(name):
                run, done, events = self.run_whole(name, how)
                self.assertEqual((run.stands, run.reason if run.stands != "finished" else ""), ("finished", ""))
                self.assertEqual([e for e in events if e["type"] == "dropped"], [])
                self.assertEqual(done, [step["id"] for step in load(name)["steps"]])

    def test_every_pipeline_file_is_run_or_excepted(self):
        self.assertEqual(listing_faults([path.stem for path in SHIPPED.glob("*.toml")], WHOLE, EXCEPTIONS), [])

    def test_the_list_check_holds_on_generated_lists(self):
        pick = random.Random(1289)
        names = ["a", "b", "c", "d", "e"]
        for _ in range(500):
            files, run_here = (set(pick.sample(names, pick.randint(0, 5))) for _ in range(2))
            exceptions = {name: pick.choice(["why", "why", " "]) for name in pick.sample(names, pick.randint(0, 5))}
            with self.subTest(files=files, run_here=run_here, exceptions=exceptions):
                sound = all((name in run_here) != (name in exceptions) for name in files) and (run_here | set(exceptions)) <= files and all(why.strip() for why in exceptions.values())
                self.assertEqual(not listing_faults(files, run_here, exceptions), sound)


if __name__ == "__main__":
    unittest.main()
