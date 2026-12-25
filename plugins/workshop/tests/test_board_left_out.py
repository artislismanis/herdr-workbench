"""A finished work item that `without_me.merge` leaves out is never under Merging by itself without your go: features/land.md."""

import isolation  # noqa: F401
import random
import unittest
from unittest import mock

import test_land
from board_acceptance_world import NOW, WORK_ITEM
from test_land import URL
from workshop.boardview import MERGES_ITSELF, Standing
from workshop.engine_base import CANCELLED, DROPPED, LANDING, MERGING, VERDICTS
from workshop.features import asks
from workshop.merging import saved_landing
from workshop.profiles import cell_for
from workshop.shell import ToolError
from workshop.store import Run, stamp

LISTED = ["S-low", "M-medium"]
CFG = {"lead": {"act": ["land", "merge"]}, "repos": {"r": {"without_me": {"merge": LISTED}}}}
AT = "2026-12-01T12:00:00+00:00"
PR = "https://github.com/o/r/pull/1"


def profiled(size="", risk="", by="label"):
    return {"size": size, "sized_by": by if size else "default", "risk": risk or "low", "rated_by": by if risk else "default"}


def draw(events, files, cell="", risk=""):
    """The group of the one finished work item's row."""
    run = Run(repo="r", key="1", repo_path="/x", base="main", pipeline=WORK_ITEM, step=len(WORK_ITEM["steps"]), stands="finished", pr=PR, cell=cell, risk=risk)
    log = [{"at": AT, "repo": "r", "key": "1", "type": "claimed"}, *({"at": AT, "repo": "r", **e} for e in events)]
    landing = saved_landing(mock.Mock(history=lambda: log), CFG, lambda file: files.get(file, {}))
    (row,) = Standing([run], [], lambda run: False, log, stamp(AT) + 60, landing=landing).rows
    return row.group


def started(**rating):
    return [{"key": "1", "type": "profiled", **profiled(**rating)}]


class Rating(unittest.TestCase):
    def test_a_work_item_with_no_size_or_no_risk_needs_you(self):
        for name, events in (("no size", started(risk="low")), ("no risk", started(size="S")), ("neither", started()), ("no event", [])):
            with self.subTest(name):
                self.assertEqual(draw(events, {}, cell="S-low"), "Needs you")

    def test_what_was_chosen_at_prepare_rates_it(self):
        chosen = [{"key": "prep-1", "type": "sized", "size": "S"}, {"key": "prep-1", "type": "rated", "risk": "low"}]
        self.assertEqual(draw(chosen, {}), MERGES_ITSELF)

    def test_a_saved_go_keeps_a_left_out_work_item_merging_by_itself(self):
        self.assertEqual(draw(started(size="S", risk="high"), {MERGING: {PR: {}}}, cell="S-high"), MERGES_ITSELF)

    def test_a_merge_no_one_gave_a_go_for_does_not(self):
        for name in ("tick", "lead"):
            with self.subTest(name):
                self.assertEqual(draw(started(size="S", risk="high"), {MERGING: {PR: {name: True}}}), "Needs you")

    def test_your_go_alone_puts_a_left_out_work_item_under_merging_by_itself(self):
        pick = random.Random(1261)
        sizes, risks = ("", "S", "M", "L"), ("", "low", "medium", "high")
        merging_itself = 0
        for case in range(3000):
            rating = {kind: (pick.choice(of), pick.choice(of)) for kind, of in (("size", sizes), ("risk", risks))}  # by label, at prepare
            floor = pick.choice(("", "M-medium", "L-high"))
            events = started(size=rating["size"][0], risk=rating["risk"][0])
            events += [{"key": "prep-1", "type": event, kind: rating[kind][1]} for kind, event in (("size", "sized"), ("risk", "rated")) if rating[kind][1]]
            cell = floor or cell_for(pick.choice(sizes), pick.choice(risks[1:]))
            kind = pick.choice(("", "wait", "held", "leave", "refuse"))
            yours = {"run": ""}
            entry = pick.choice((None, yours, {"tick": True}, {"lead": True}))
            files = {
                VERDICTS: {"at": stamp(AT), "prs": {PR: {"kind": kind, "why": "why"}} if kind else {}},
                MERGING: {PR: entry} if entry else {},
                LANDING: {PR: {"ready": True}} if pick.random() < 0.3 else {},
                DROPPED: {},
                CANCELLED: {},
            }
            highest = {}
            for axis, order, part in (("size", sizes, 0), ("risk", risks, 1)):
                own = [value for value in rating[axis] if value]
                highest[axis] = max([*own, cell.split("-")[part]], key=lambda value: order.index(value) if value in order else 0) if own else ""
            group = draw(events, files, cell=cell, risk=pick.choice(("", "low")))
            if entry == yours:
                self.assertEqual(group, MERGES_ITSELF, (case, rating, cell, kind))
            else:
                if f"{highest['size']}-{highest['risk']}" not in LISTED:
                    self.assertNotEqual(group, MERGES_ITSELF, (case, rating, cell, kind, entry))
                merging_itself += group == MERGES_ITSELF
        self.assertGreater(merging_itself, 0, "the cases reach the group")


class AfterATick(test_land.Lands):
    """The verdict comes from a real tick, which stops before its merge rule reads the rating."""

    def rate(self, risk):
        self.labels = ["size-s", f"risk-{risk}"]
        self.change(cell=f"S-{risk}")
        self.engine.store.event(self.run_, "profiled", cell=f"S-{risk}", size="S", sized_by="label", risk=risk, rated_by="label", decided="workshop", floor="")

    def listed_under(self):
        no_labels = mock.patch.object(self, "labels", None)  # a read of a label would fail
        with no_labels, mock.patch("workshop.shell.run", side_effect=AssertionError("a call")), mock.patch("workshop.tools.run", side_effect=AssertionError("a call")):
            standing = Standing.of(self.engine.store, self.engine.reviewable, self.engine.clock(), landing=saved_landing(self.engine.store, self.cfg()))
        (row,) = [row for row in standing.rows if row.url == URL]
        return row.group

    def reply_holds(self):
        self.other("reply-9", state="working", replying=True)
        self.tick()

    def question_holds(self):
        with mock.patch("workshop.features.asks.listing", return_value=[asks.Found("x", "lead", "Is DE-1 safe to merge?")]):
            self.tick()

    def test_a_held_pr_is_listed_by_its_rating(self):
        for hold in (self.reply_holds, self.question_holds):
            for risk, group in (("high", "Needs you"), ("low", MERGES_ITSELF)):
                with self.subTest(hold=hold.__name__, risk=risk):
                    self.setUp()
                    self.rate(risk)
                    self.assertEqual(self.listed_under(), group, "before any tick")
                    hold = getattr(self, hold.__name__)
                    hold()
                    self.assertEqual(self.engine.store.read(VERDICTS)["prs"][URL]["kind"], "held")
                    self.assertEqual(self.listed_under(), group)

    def test_labels_the_tick_cannot_read_leave_the_last_rating(self):
        self.rate("low")
        self.labels = ["size-s", "risk-high"]
        self.reply_holds()
        with mock.patch("workshop.features.land.pr_cell", side_effect=ToolError("HTTP 502")):
            self.tick()
        self.assertEqual(self.listed_under(), "Needs you")
        self.assertIn(f"rating {URL}: HTTP 502", [e.get("reason") for e in self.kinds("check_failed")])


for name in [name for name in dir(test_land.Lands) if name.startswith("test_")]:
    setattr(AfterATick, name, None)  # test_land runs them


if __name__ == "__main__":
    unittest.main()
