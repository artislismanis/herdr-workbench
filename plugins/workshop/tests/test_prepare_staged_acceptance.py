import isolation  # noqa: F401
import contextlib
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import __main__ as cli  # noqa: E402
from workshop.share import build  # noqa: E402
from test_launch import Sized  # noqa: E402
from test_share import ev, spread  # noqa: E402

STAGED = "prepare-staged"


class StagedByLaunch(Sized):
    STAGED_CFG = {"repos": {"r": {"path": "/x", "prepare_pipeline": STAGED}}}

    def begin(self, cfg, size="", risk=""):
        with contextlib.redirect_stdout(io.StringIO()):
            return cli.begin_prepare(self.engine, cfg, "r/7", size, risk)

    def started(self):
        call = self.engine.start.call_args
        return [step["id"] for step in call.args[4]["steps"][call.kwargs["at"] : call.kwargs["until"]]]

    def test_a_high_risk_l_ticket_and_one_with_no_size_start_the_outline(self):
        self.inner.labels.return_value = ["size-l", "risk-low"]
        for size, risk in (("L", "high"), ("", "")):
            with self.subTest((size, risk)):
                self.engine.start.reset_mock()
                self.begin(self.STAGED_CFG, size, risk)
                self.assertEqual(self.engine.start.call_args.args[4]["name"], STAGED)
                self.assertEqual(self.started()[:1], ["outline"])

    def test_a_designed_ticket_with_no_size_a_small_size_or_a_plan_starts_the_queue(self):
        for labels in (["designed"], ["designed", "size-s"], ["planned", "designed"]):
            with self.subTest(labels):
                self.engine.start.reset_mock()
                self.inner.labels.return_value = [*labels, "risk-low", *([] if "size-s" in labels else ["size-l"])]
                self.begin(self.STAGED_CFG)
                self.assertEqual(self.started(), ["queue"])


class StagedInExport(unittest.TestCase):
    def test_a_staged_ticket_has_its_own_minutes_to_sign_off(self):
        def prepared(key, usd, hours, steps):
            return [
                ev("sized", 3, 10, key=f"prep-{key}", size="L", by="you", suggested=""),
                *(ev("spent", 3, 10, key=f"prep-{key}", step=step, turns=1, tokens_in=1, tokens_out=1, minutes=1.0, usd=usd) for step in steps),
                ev("signed_off", 3, 10 + hours, key=f"prep-{key}", step=steps[-1], section="Design"),
            ]

        log = [*prepared("1", 2.0, 1, ["outline", "explore-1", "light-3", "join"]), *prepared("2", 4.0, 2, ["requirements", "design"])]
        found = {(p["size"], p["style"]): p for p in build(log, "", "2026-12-20", None, None)["prepare"]}
        self.assertEqual((found["L", "staged"]["minutes"], found["L", "talked"]["minutes"]), (spread(60.0), spread(120.0)))


if __name__ == "__main__":
    unittest.main()
