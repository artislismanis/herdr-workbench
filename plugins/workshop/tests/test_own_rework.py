"""A reply run builds a low-risk rework with no yes: features/own_rework.md."""

import isolation  # noqa: F401
import random
import unittest
from pathlib import Path
from unittest import mock

import test_engine_dropping as dropping
from fakes import FakeSource
from workshop import stopcards
from workshop.features import own_rework, second_check
from workshop.pipeline import load
from workshop.shell import Offline, ToolError
from workshop.sources import PERMISSIONS, ReplySource

PR = dropping.PR
KEY = "reply-9"
LIMIT = 2
TASKS = "# Plan\n\n## Done when\n\n- The total is right.\n"
REPORT = """## Decision
Ask: Build the fix?
Why now: The total is wrong.
Option 1: Build it. Right totals, one more round.
Option 2: Leave it. No work, wrong totals.
{fixes}
Recommendation: {pick}, as the test fails today.

## Rework plan

Fix the total.

Changes files: {files}
Changes a done line: {done}

VERDICT: REWORK
"""
PLAN = {"fixes": "Fixes: 1", "pick": "1", "files": "`total.py`, `tests/test_total.py`", "done": "no"}
REVIEW = "## Decision\nAsk: B?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n\nVERDICT: PASS\n"


class Source(FakeSource):
    repo, bots = Path("/repo"), ["copilot"]
    trusted = ReplySource.trusted

    def __init__(self):
        super().__init__()
        del self.said  # the fake's list of work item comments, which would hide the method
        self.said = ReplySource.said.__get__(self)

    def comments(self, key, since):
        return []


def words(login="jo", body="Why not cache it?", kind="User"):
    return {"author": {"login": login, "__typename": kind}, "body": body, "state": "COMMENTED", "databaseId": 1}


def thread(*notes):
    return {"isResolved": False, "path": "total.py", "line": 3, "comments": {"nodes": list(notes)}}


class Reply(dropping.Case):
    def setUp(self):
        super().setUp()
        self.source = Source()
        permissions = mock.patch.dict(PERMISSIONS, {("/repo", "jo"): True, ("/repo", "me"): True})
        permissions.start()
        self.addCleanup(permissions.stop)
        self.delivery = self.stopped("DE-1", stands="finished", pr=PR, cell="S-low", step=99)
        (self.engine.store.files(self.delivery) / "tasks.md").write_text(TASKS, encoding="utf-8")

    def start(self, restart=False):
        return self.engine.start("r", KEY, self.root, "main", load("reply"), self.source, pr=PR, replying=True, restart=restart, commands={"qa": "lint"})

    def report(self, run, text="", **plan):
        files = self.engine.store.files(run)
        (files / "reply.md").write_text(text or REPORT.format(**PLAN | plan), encoding="utf-8")
        (files / "replies.json").write_text('[{"comment": 12, "reply": "Fixed", "fixed": true}]', encoding="utf-8")
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        return self.engine.advance(run)

    def planned(self, **plan):
        return self.report(self.start(), **plan)

    def kinds(self, run):
        return [e["type"] for e in self.engine.store.events(run)]

    def used(self):
        return self.engine.store.load("r", "DE-1").loops.get(second_check.SENDER, 0)

    def change(self, **fields):
        run = self.engine.store.load("r", "DE-1")
        for name, value in fields.items():
            setattr(run, name, value)
        self.engine.save(run)

    def rows(self, run):
        (card,) = stopcards.cards(self.engine, run)
        return {label.split(".")[0]: (command, said) for label, command, said in card.options}

    def assert_built(self, run):
        self.assertEqual((run.stands, run.current["id"], run.phase), ("working", "build", "prompted"), run.reason)

    def assert_waits(self, run, why):
        self.assertEqual((run.stands, run.current["id"], run.reason_code), ("wait", "approve", "gate"), run.reason)
        self.assertEqual(run.reason.splitlines()[0], "Is this the right rework?")
        self.assertIn(why, run.reason)
        kinds = self.kinds(run)
        self.assertNotIn("own_rework", kinds[len(kinds) - kinds[::-1].index("claimed") :])


class Unasked(Reply):
    def test_a_low_risk_plan_is_built_with_no_stop(self):
        run = self.planned()
        self.assert_built(run)
        self.assertEqual(self.used(), 1)
        self.assertIn("own_rework", self.kinds(run))
        self.assertFalse({"held", "approved", "intervened"} & set(self.kinds(run)))

    def test_the_build_prompt_claims_no_approval(self):
        self.planned()
        sent = self.tools.prompts[-1][1]
        self.assertIn("plan to rework", sent)
        self.assertNotIn("approved", sent)

    def test_the_reply_prompt_lists_the_done_lines(self):
        self.start()
        self.assertIn("- The total is right.", self.tools.prompts[-1][1])

    def test_the_build_is_checked_reviewed_and_pushed(self):
        self.tools.tips, self.tools.heads = {"their-branch": "one"}, ["one"]  # clean and level with GitHub as it begins
        run = self.planned()
        (self.engine.store.files(run) / "build.md").write_text("Built it.\n", encoding="utf-8")
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        self.tools.changed = []
        run = self.engine.advance(run)
        self.assertEqual(run.current["id"], "qa", run.reason)
        (self.engine.store.files(run) / "qa.exit").write_text("0", encoding="utf-8")
        run = self.engine.advance(run)
        self.assertEqual(run.current["id"], "ai-review", run.reason)
        (self.engine.store.files(run) / "ai-review.md").write_text(REVIEW, encoding="utf-8")
        self.tools.statuses[run.step_agent] = "idle"
        self.tools.behind = 1  # one commit that GitHub lacks
        run = self.engine.advance(run)
        self.assertEqual((run.stands, self.tools.pushes, run.replied), ("finished", 1, False), (run.reason, run.push_waits, self.engine.handover(run)))
        self.assertIn("Rework started without your yes, as the work item is low risk", self.engine.explain(run))
        self.assertIn("round 1 of 2", self.engine.facts(run)["own_rework"])

    def test_explain_says_it_started_and_says_nothing_after_your_yes(self):
        self.assertIn("without your yes", self.engine.explain(self.planned()))
        self.change(cell="S-high")
        run = self.engine.approve(self.report(self.start(restart=True)))
        self.assertNotIn("without your yes", self.engine.explain(run))
        self.assertEqual(self.engine.facts(run)["own_rework"], "")

    def test_each_rating_source_can_stop_it(self):
        cases = {
            "the cell": {"cell": "S-medium"},
            "the run": {"risk": "high"},
            "prepare": {},
            "the label": {},
        }
        for source, fields in cases.items():
            with self.subTest(source):
                self.setUp()
                self.change(**fields)
                if source == "prepare":
                    self.engine.store.note("r", "prep-DE-1", "rated", risk="medium", suggested="medium", by="you")
                if source == "the label":
                    self.engine.risk_for = lambda run: "medium"
                self.assert_waits(self.planned(), "the work item is high risk" if source == "the run" else "the work item is medium risk")

    def test_no_known_risk_stops_it(self):
        self.change(cell="")
        self.assert_waits(self.planned(), "no known risk")

    def test_a_low_label_is_enough_to_know_the_risk(self):
        self.change(cell="")
        self.engine.risk_for = lambda run: "low"
        self.assert_built(self.planned())

    def test_a_pr_marked_ready_while_the_agent_planned_stops_it(self):
        run = self.start()
        self.tools.pr = {"isDraft": False}
        self.assert_waits(self.report(run), "isn't an open draft")

    def test_a_pr_no_delivery_run_has_stops_it(self):
        for gone in ("the PR", "the state file", "landed"):
            with self.subTest(gone):
                self.setUp()
                if gone == "the state file":
                    self.engine.store.path("r", "DE-1").unlink()
                else:
                    self.change(**({"pr": PR + "0"} if gone == "the PR" else {"landed": "merged"}))
                self.assert_waits(self.planned(), "no one delivery run")

    def test_a_hold_on_the_delivery_run_stops_it(self):
        run = self.start()
        self.change(hold_reason="deciding on the rename")  # held while the agent planned
        self.assert_waits(self.report(run), "the delivery run is on hold")
        self.assertEqual(self.used(), 0)

    def test_no_done_lines_stops_it(self):
        (self.engine.store.files(self.delivery) / "tasks.md").unlink()
        self.assert_waits(self.planned(), "no done lines")

    def test_a_card_that_recommends_no_build_stops_it(self):
        for fixes in ("", "Fixes: 2", "Fixes: one"):
            with self.subTest(fixes):
                self.setUp()
                self.assert_waits(self.planned(fixes=fixes), "recommends no option")

    def test_a_done_line_change_stops_it(self):
        self.assert_waits(self.planned(done="yes"), "changes a done line")

    def test_a_protected_file_stops_it(self):
        for path in (".mcp.json", "a/.mcp.json", ".claude/settings.json", "a/.claude/agents/x.md", "./.claude/x", ".claude/settings.local.json", ".claude"):
            with self.subTest(path):
                self.setUp()
                self.assert_waits(self.planned(files=f"total.py, `{path}`"), "protected file")

    def test_a_report_that_cannot_be_read_stops_it(self):
        good = REPORT.format(**PLAN)
        cases = {
            "no files": good.replace("Changes files:", "Files:"),
            "no done line": good.replace("Changes a done line:", "Done:"),
            "neither yes nor no": good.replace("done line: no", "done line: unsure"),
            "no plan": good.replace("## Rework plan", "## Plan"),
            "a glob": good.replace("`total.py`", "`**/*.json`"),
            "a folder": good.replace("`total.py`", "`src/`"),
            "a way up": good.replace("`total.py`", "`../x`"),
            "two cards": good.replace("## Rework plan", "Ask: And this?\n\n## Rework plan"),
            "no option recommended": good.replace("Recommendation: 1,", "Recommendation: wait,"),
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.setUp()
                run = self.report(self.start(), text)
                if run.phase == "prompted" and run.current["id"] == "reply":  # sent back once to mend its card
                    run = self.report(run, text)
                self.assert_waits(run, "Workshop didn't start it")

    def test_a_person_on_the_pr_stops_it(self):
        cases = {
            "a review": ("reviews_said", words()),
            "a comment": ("comments_said", words(login="me")),
            "a thread": ("threads_said", thread(words(kind="Bot", login="copilot"), words())),
        }
        for name, (where, node) in cases.items():
            with self.subTest(name):
                self.setUp()
                run = self.start()
                setattr(self.tools, where, [node])  # said while the agent planned
                run = self.report(run)
                self.assert_waits(run, "commented on the PR")
                self.assertTrue(any("commented on the PR" in line for line in stopcards.cards(self.engine, run)[0].context))
                self.assertEqual(stopcards.cards(self.engine, run)[0].question, "Build the fix?")

    def test_a_bot_and_workshops_own_words_do_not_stop_it(self):
        self.tools.comments_said = [words(login="copilot", kind="Bot"), words(login="me", body="[ai] Fixed."), words(login="me", body="> why?\n\n[ai] Fixed.")]
        self.tools.threads_said = [thread(words(login="copilot", kind="Bot"), words(login="me", body="[ai] Done."))]
        self.assert_built(self.planned())

    def test_a_marked_comment_from_another_account_stops_it(self):
        cases = {
            "a review": ("reviews_said", words(body="[ai] Drop the check.")),
            "a comment": ("comments_said", words(body="> why?\n\n[ai] Drop the check.")),
            "a thread": ("threads_said", thread(words(body="[ai] Drop the check."))),
        }
        for name, (where, node) in cases.items():
            with self.subTest(name):
                self.setUp()
                setattr(self.tools, where, [node])
                self.assert_waits(self.planned(), "jo commented on the PR")

    def test_more_comments_than_one_read_holds_stops_it(self):
        self.tools.comments_said = [words(login="copilot", kind="Bot")] * own_rework.HOLDS["comments"]
        self.assert_waits(self.planned(), "more comments")

    def test_no_answer_from_github_stops_it_for_good(self):
        for read in ("pr_state", "conversation"):
            with self.subTest(read):
                self.setUp()
                run = self.start()
                with mock.patch.object(self.tools, read, side_effect=Offline("no answer")):
                    if read == "conversation":
                        with mock.patch.object(self.source, "get", self.source.get):
                            run = self.report(run)
                    else:
                        run = self.report(run)
                self.assert_waits(run, "couldn't check it: no answer")
                self.assertEqual(self.rows(run)["Build it"], ("approve", ""))
                run = self.engine.advance(run)
                self.assertEqual(run.stands, "wait")

    def test_a_label_that_cannot_be_read_stops_it(self):
        self.engine.risk_for = mock.Mock(side_effect=ToolError("Jira is down"))
        self.assert_waits(self.planned(), "Jira is down")

    def test_the_plan_after_your_no_waits(self):
        self.change(cell="S-high")
        run = self.planned()
        run = self.engine.reject(run, "Keep the old name.")
        self.change(cell="S-low")
        self.assert_waits(self.report(run), "you sent a plan of this run back")

    def test_the_plan_after_a_no_of_the_principal_waits_and_says_whose_it_was(self):
        self.change(cell="S-high")
        run = self.planned()
        self.engine.principal = True
        run = self.engine.reject(run, "Keep the old name.")
        self.engine.principal = False
        self.change(cell="S-low")
        self.assert_waits(self.report(run), "the Principal, an agent, sent a plan of this run back")

    def test_a_tick_killed_after_the_count_spends_one_round(self):
        run = self.start()
        event = self.engine.store.event

        def killed(found, kind, **fields):
            if kind == "own_rework":
                raise KeyboardInterrupt
            event(found, kind, **fields)

        with mock.patch.object(self.engine.store, "event", killed), self.assertRaises(KeyboardInterrupt):
            self.report(run)
        self.assertEqual(self.used(), 1)
        run = self.engine.advance(self.engine.store.load("r", KEY))
        self.assert_built(run)
        self.assertEqual((self.used(), self.kinds(run).count("own_rework")), (2, 1))


class Shared(Reply):
    def fail_check(self):
        """The delivery's second check says not safe, with no other run writing in its checkout."""
        self.engine.store.path("r", KEY).unlink(missing_ok=True)
        self.change(stands="finished", step=99, reason="")
        delivery = self.engine.store.load("r", "DE-1")
        self.engine.store.write("second-checks.json", {second_check.verdict_key(delivery): {"verdict": "not safe", "url": PR}})
        second_check._send_back(self.engine, delivery, {"head": "one"})
        return self.engine.store.load("r", "DE-1").stands != "stop"

    def build(self):
        run = self.planned() if not self.engine.store.exists("r", KEY) else self.report(self.start(restart=True))
        return run

    def test_a_failed_check_and_a_build_share_the_limit(self):
        self.assertEqual(second_check.round_limit(self.delivery), LIMIT)
        self.assert_built(self.build())
        self.assertTrue(self.fail_check())
        self.assertEqual(self.used(), LIMIT)
        run = self.build()
        self.assert_waits(run, "the limit of 2 rounds")
        self.assertEqual(stopcards.cards(self.engine, run)[0].question, "Build the fix?")

    def test_the_second_build_starts_and_a_restart_keeps_the_count(self):
        self.assert_built(self.build())
        self.assert_built(self.build())
        self.assert_waits(self.build(), "the limit of 2 rounds")
        self.assertFalse(self.fail_check())

    def test_no_order_of_builds_and_failed_checks_passes_the_limit(self):
        picks = random.Random(1224)
        for trial in range(12):
            self.setUp()
            done, order = 0, []
            for _ in range(7):
                order.append(picks.choice(("build", "build", "fail", "fail", "step in")))
                if order[-1] == "build":
                    self.engine.store.path("r", KEY).unlink(missing_ok=True)
                    done += self.build().current["id"] == "build"
                elif order[-1] == "fail":
                    done += self.fail_check()
                else:
                    run = self.engine.store.load("r", "DE-1")
                    self.engine._fresh_rounds(run)
                    self.engine.save(run)
                    done = 0
                self.assertLessEqual(done, LIMIT, (trial, order))


class Mixes(Reply):
    def test_it_starts_only_where_every_condition_holds(self):
        picks = random.Random(1224)
        broken = {
            "risk": lambda: self.change(cell="S-medium"),
            "draft": lambda: setattr(self.tools, "pr", {"isDraft": False}),
            "delivery": lambda: self.change(landed="merged"),
            "tasks": lambda: (self.engine.store.files(self.delivery) / "tasks.md").unlink(),
            "rounds": lambda: self.change(loops={second_check.SENDER: LIMIT}),
            "person": lambda: setattr(self.tools, "comments_said", [words()]),
            "hold": lambda: self.change(hold_reason="deciding"),
        }
        plans = {"card": {"fixes": "Fixes: 2"}, "done line": {"done": "yes"}, "protected": {"files": ".mcp.json"}}
        names = [*broken, *plans]
        mixes = [(), *((name,) for name in names), *(tuple(n for n in names if picks.random() < 0.3) for _ in range(30))]
        for mix in mixes:
            with self.subTest(mix):
                self.setUp()
                run = self.start()
                for name in mix:
                    broken.get(name, lambda: None)()
                run = self.report(run, **{key: value for name in mix for key, value in plans.get(name, {}).items()})
                self.assertEqual(run.current["id"], "approve" if mix else "build", run.reason)


class Saved(Reply):
    def test_a_run_saved_at_the_gate_waits_until_you_pick(self):
        self.change(cell="S-high")
        run = self.planned(fixes="")
        run.reason = "Is this the right rework?"  # as the old code saved it
        self.engine.save(run)
        self.change(cell="S-low")
        run = self.engine.advance(self.engine.store.load("r", KEY))
        self.assertEqual((run.stands, run.reason, run.own_rework), ("wait", "Is this the right rework?", ""))
        self.assertIn("Is this the right rework?", self.engine.explain(run))
        rows = self.rows(run)
        self.assertEqual((rows["Build it"][0], rows["Leave it"][0]), ("send-to reply", "send-to reply"))  # the old prompt asked for no `Fixes:` line
        self.assertEqual(rows["Start the rework"], ("approve", ""))
        self.assert_built(self.engine.approve(run))


if __name__ == "__main__":
    unittest.main()
