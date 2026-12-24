import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop.engine_base import PROMPT_MINUTES  # noqa: E402
from workshop.features import ladder  # noqa: E402
import test_ladder  # noqa: E402
import test_second_check  # noqa: E402


class KeptAgentAtWork(test_ladder.Ladder):
    """A kept agent that stopped at a prompt is still in its pane."""

    def test_a_retry_replaces_it_to_take_the_rung(self):
        run = self.begin(build="fix-ci", fresh=False)
        self.tools.statuses[self.agent(run)] = "blocked"
        self.tools.at_work = {run.pane}
        run = self.engine.advance(run)
        self.now += PROMPT_MINUTES * 60 + 1
        run = self.engine.advance(run)
        self.assertEqual(run.status, "parked")
        old, prompted = run.pane, len(self.tools.prompts)
        run = self.engine.retry(run, "Try the other file")
        self.assertEqual((run.status, len(self.tools.prompts)), ("running", prompted + 1))
        self.assertIn(old, self.tools.closed)
        self.assertEqual((self.on(run), [up[4] for up in self.ups(run)]), (("sonnet", "high"), ["retry"]))


class SentBackBySecondCheck(test_second_check.Checks):
    def judged(self, head, report):
        """The delivery finishes at `head`, its second check reports, and the tick acts on it."""
        run = self.run_()
        self.engine.store.event(run, "finished", pr=run.pr, pipeline="ticket")
        run.status, run.pushed, self.tools.heads = "done", head, [head]
        run.step, run.phase = len(run.pipeline["steps"]) - 1, ""
        self.github(head)
        self.engine.save(run)
        self.tick()
        (check,) = [c for c in self.checks() if c.status == "running"]
        (self.engine.store.files(check) / "check.md").write_text(report, encoding="utf-8")
        self.tools.statuses[check.step_agent] = "idle"
        self.engine.advance(check)
        self.tools.statuses[self.run_().agent] = "idle"
        self.tick()

    def figures(self):
        return ladder.figures(self.engine.store.history())

    def test_its_rung_is_fixed_only_once_it_says_safe(self):
        self.delivery(ladder=["xhigh", "fable"], rungs={"implement": {}})
        self.judged("one", test_second_check.NOT_SAFE)
        self.judged("two", test_second_check.NOT_SAFE)
        self.assertEqual(self.figures(), {"1": {"taken": 1, "fixed": 0, "open": 0}, "2": {"taken": 1, "fixed": 0, "open": 1}})
        self.judged("three", test_second_check.SAFE)
        self.assertEqual(self.figures()["2"], {"taken": 1, "fixed": 1, "open": 0})


for suite, base in ((KeptAgentAtWork, test_ladder.Ladder), (SentBackBySecondCheck, test_second_check.Checks)):
    for name in [n for n in dir(base) if n.startswith("test_") and n not in vars(suite)]:
        setattr(suite, name, None)  # its own tests run in the file of its base

del suite, base  # pytest would collect the last one twice

if __name__ == "__main__":
    unittest.main()
