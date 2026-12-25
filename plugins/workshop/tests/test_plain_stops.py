"""Plain stops that a rule runs once more: docs/reference/lead-agent.md, "What it keeps, and what it proposes"."""

import isolation  # noqa: F401
import json
import random
import re
import unittest
from unittest import mock

from fakes import HOOKS, Case, to_draft
from test_stop_figures import WAITS, filled, parked
from test_stop_readers import NEW_RULES, OLD_RULES, RAW
from workshop import lead, rules, stats
from workshop.engine import STEP_TIMEOUT
from workshop.engine_base import Park
from workshop.reason_codes import CODES, RETRIES
from workshop.shell import ToolError
from workshop.store import Run

OLD_WAITS = {"agent gone": 0, "time limit": 0, "Copilot": 600, "CI pending": 0, "GitHub": 300, "quiet": 0, "API error": 60}
NO_REPORT = "The last agent on this step ended without writing its report."
OUT_OF_TIME = "The last agent on this step ran out of time. Its commits and edits are in the worktree. Keep them, commit what is there and finish in small steps."


def old_rule_for(engine, run, step, reason, code):
    """What took a stop before the plain ones were added."""
    rule = next((one for one in rules.RULES if one.name in OLD_RULES and code == RETRIES[one.name][0] and re.match(OLD_RULES[one.name], reason)), None)
    if rule is None or run.check_of or step["kind"] == "gate" or step.get("interactive") and rule != rules.QUIET or run.ruled.get(f"{step['id']}:{rule.name}", 0) >= rule.times:
        return None
    if rule in (rules.GONE, rules.TIME) and engine._asks(run):
        return None
    if rule == rules.TIME and step["kind"] == "command" and step["id"] != "qa":
        return None
    if rule == rules.TIME and step["kind"] == "agent" and (not step.get("fresh") or engine._report(run, step).exists()):
        return None
    if rule == rules.GITHUB and not engine._repeats_nothing(run, step):
        return None
    return rule


class PlainStops(Case):
    def setUp(self):
        super().setUp()
        self.panes, self.order = {}, []
        start, close = self.tools.start_agent, self.tools.close_pane

        def started(name, pane, *args, **kwargs):
            start(name, pane, *args, **kwargs)
            self.panes[pane] = name
            self.order.append(("start", name))

        def closed(pane):  # herdr knows no agent whose pane has closed
            close(pane)
            self.tools.statuses[self.panes.get(pane)] = "gone"
            self.order.append(("close", self.panes.get(pane)))

        self.tools.start_agent, self.tools.close_pane = started, closed

    def begin(self, step="tasks"):
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, commands={"qa": "x"})
        if step != "tasks":
            run = self.finish_agent(run, run.agent, "tasks", "VERDICT: READY\n")
        if step == "qa":
            run = self.finish_agent(run, run.step_agent, "implement")
        self.assertEqual((run.current["id"], run.phase), (step, "prompted"))
        return run

    def ends(self, run):
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        return self.engine.advance(run)

    def overruns(self, run):
        self.now += STEP_TIMEOUT * 4
        run.deadline_from = self.now  # the deadline of twice the limit has its own tests
        return self.engine.advance(run)

    def dies(self, run):
        self.tools.dead = {4242}
        run = self.engine.advance(run)
        self.tools.dead = set()
        return run

    def ruled(self):
        return [(e["step"], e["rule"]) for e in self.engine.store.history() if e["type"] == "rule_retried"]

    def heard(self):
        return len(self.tools.notes), len(self.source.reports), self.source.moves.count("blocked")

    def test_a_qa_that_died_runs_once_more_ten_minutes_later_and_nobody_hears(self):
        run = self.begin("qa")
        before = self.heard()
        run = self.dies(run)
        self.assertEqual((run.status, run.reason, run.wake_at, self.heard(), lead.stopped(run)), ("running", "", self.now + 600, before, ""))
        self.now += 599
        self.assertEqual(self.engine.advance(run).phase, "")
        self.now += 1
        run = self.engine.advance(run)
        self.assertEqual((run.phase, self.tools.commands), ("prompted", ["x", "x"]))
        self.assertTrue(self.dies(run).reason.startswith("qa process died without an exit code. See "))
        self.assertEqual((run.status, self.ruled(), stats._rules(self.engine.store.history())), ("parked", [("qa", "process died")], {"process died": 1}))

    def test_a_qa_that_died_and_changed_files_or_cant_be_checked_parks_at_once(self):
        for touched in (mock.Mock(return_value=["uv.lock"]), mock.Mock(side_effect=ToolError("a file went away"))):
            self.setUp()
            run = self.begin("qa")
            self.tools.touched = touched
            self.assertEqual((self.dies(run).status, self.ruled()), ("parked", []))

    def test_a_step_with_no_report_gets_one_new_agent_told_which_file_is_missing(self):
        for step in ("tasks", "implement"):
            with self.subTest(step):
                self.setUp()
                run = self.begin(step)
                old, before = run.step_agent or run.agent, self.heard()
                self.order.clear()
                run = self.ends(run)
                new = run.step_agent or run.agent
                self.assertEqual((run.status, run.phase, self.heard(), self.order), ("running", "prompted", before, [("close", old), ("start", new)]))
                self.assertIn(f"{NO_REPORT} The missing file is `{self.kept() / step}.md`.", self.tools.prompts[-1][1])
                self.assertEqual(self.engine.store.load("repo", "DE-1").restarted, [])
                run = self.ends(run)
                self.assertEqual((run.status, run.reason, self.ruled()), ("parked", f"{step} finished without writing {step}.md.", [(step, "no report")]))
                self.assertEqual(len([e for e in self.engine.store.history() if e["type"] == "spent" and e["step"] == step]), 2)

    def test_an_agent_herdr_still_lists_after_its_pane_closed_is_not_prompted_again(self):
        run = self.begin()
        self.tools.close_pane = self.tools.closed.append
        started = len(self.tools.started)
        run = self.ends(run)
        self.assertEqual((run.phase, len(self.tools.started)), ("prompted", started + 1))

    def test_a_restarted_step_keeps_its_findings_after_no_report(self):
        run = self.finish_agent(self.to_verify(), "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: CHANGES_NEEDED\n")
        first = self.tools.prompts[-1][1].partition("\n\n")[2].strip()
        self.assertIn(f"{self.kept() / 'ai-review.md'}", first)
        self.ends(run)
        again = self.tools.prompts[-1][1].partition("\n\n")[2].strip()
        self.assertEqual(again.partition(f"\n\n{NO_REPORT}")[0], first)

    def test_a_late_report_of_the_old_agent_is_never_the_new_ones(self):
        run, close = self.begin(), self.tools.close_pane
        self.tools.close_pane = lambda pane: (close(pane), (self.kept() / "tasks.md").write_text("VERDICT: READY\n", encoding="utf-8"))
        run = self.ends(run)
        self.assertEqual((run.current["id"], run.phase, (self.kept() / "tasks.md").exists()), ("tasks", "prompted", False))

    def test_an_implement_out_of_time_goes_on_from_its_work_and_its_report(self):
        for begun in (False, True):
            with self.subTest(begun=begun):
                self.setUp()
                run = self.begin("implement")
                self.tools.changed, self.tools.heads = [" M a.py"], ["made", "two"]
                if begun:
                    (self.kept() / "implement.md").write_text("Half done.", encoding="utf-8")
                work = [list(self.tools.changed), list(self.tools.heads), self.tools.commits.copy()]
                run = self.overruns(run)
                self.assertEqual((run.status, run.phase, run.step_agent, self.ruled()), ("running", "prompted", "ws-fd420d-de-1-implement-2", [("implement", "time limit")]))
                self.assertEqual([self.tools.changed, self.tools.heads, self.tools.commits], work)
                self.assertIn(OUT_OF_TIME, self.tools.prompts[-1][1])
                self.assertEqual(f"wrote `{self.kept() / 'implement-1.md'}`. Start from it" in self.tools.prompts[-1][1], begun)
                self.assertEqual(self.overruns(run).status, "parked")

    def test_a_step_parks_where_a_call_was_denied_in_its_round(self):
        for step, how, begun, status in (("tasks", self.ends, False, "parked"), ("implement", self.ends, False, "parked"), ("implement", self.overruns, True, "parked"), ("implement", self.overruns, False, "running")):
            with self.subTest(step, how=how.__name__, begun=begun):
                self.setUp()
                run = self.begin(step)
                self.tools.denials = [("call-1", "Bash", "tool_rule")]
                if begun:
                    (self.kept() / "implement.md").write_text("Half done.", encoding="utf-8")
                run = how(run)
                self.assertEqual((run.status, len(self.ruled())), (status, int(status == "running")), run.reason)
                self.assertRegex(run.reason, "^$" if status == "running" else "finished without writing|ran past its time limit")

    def test_a_step_the_usage_limit_ended_with_no_reset_to_read_parks(self):
        run, self.tools.hit_limit = self.begin(), True
        self.assertEqual((self.ends(run).status, self.ruled()), ("parked", []))

    def test_hooks_that_changed_stop_the_run_before_the_new_agent_starts(self):
        for how in (self.ends, self.overruns):
            self.setUp()
            run = self.begin("implement")
            self.tools.files_on_disk[self.tools.work / ".claude" / "settings.json"] = HOOKS
            started = list(self.tools.started)
            run = how(run)
            self.assertEqual((run.status, run.reason_code, self.tools.started), ("parked", "rule", started))
            self.assertIn("adds or changes hooks", run.reason)

    def test_a_restart_that_fails_parks_with_the_first_stop_and_the_rule_unused(self):
        for step, how, call in (("tasks", self.ends, "close_pane"), ("tasks", self.ends, "split"), ("tasks", self.ends, "start_agent"), ("implement", self.ends, "close_pane"), ("implement", self.ends, "split"), ("implement", self.overruns, "close_pane"), ("implement", self.overruns, "split"), ("implement", self.overruns, "prompt")):
            with self.subTest(step, how=how.__name__, call=call):
                self.setUp()
                run = self.begin(step)
                with mock.patch.object(self.tools, call, side_effect=ToolError(f"herdr {call} failed")):
                    run = how(run)
                said = f"{step} finished without writing {step}.md." if how == self.ends else "implement ran past its time limit. Look at agent"
                self.assertEqual((run.status, run.ruled, self.ruled(), run.restarted, run.reason.startswith(said)), ("parked", {}, [], [], True), run.reason)
                self.assertTrue([e for e in self.engine.store.history() if e["type"] == "check_failed" and f"herdr {call} failed" in e["reason"]])

    def test_a_rule_has_its_go_on_the_next_stop_after_a_restart_that_failed(self):
        for call in ("close_pane", "split", "start_agent"):
            with self.subTest(call):
                self.setUp()
                run = self.begin()
                with mock.patch.object(self.tools, call, side_effect=ToolError(f"herdr {call} failed")):
                    run = self.ends(run)
                run = self.ends(self.engine.retry(run))
                self.assertEqual((run.status, run.phase, run.ruled, self.ruled()), ("running", "prompted", {"tasks:no report": 1}, [("tasks", "no report")]))

    def test_a_close_that_fails_leaves_the_run_on_the_pane_of_its_agent(self):
        run = self.begin()
        old, self.tools.split = run.pane, lambda pane, path: "p9"
        with mock.patch.object(self.tools, "close_pane", side_effect=ToolError("herdr close failed")):
            run = self.ends(run)
        self.assertEqual((run.status, run.pane), ("parked", old))

    def test_a_qa_that_cant_start_again_after_its_wait_isnt_counted(self):
        run = self.dies(self.begin("qa"))
        self.assertEqual(self.ruled(), [("qa", "process died")])  # the log says why it waits
        self.now += 600
        with mock.patch.object(self.tools, "start_command", side_effect=OSError("no process left")):
            run = self.engine.advance(run)
        self.assertEqual((run.status, run.ruled, stats._rules(self.engine.store.history())), ("parked", {}, {}))
        self.assertTrue(run.reason.startswith("qa process died without an exit code. See "), run.reason)

    def test_a_close_that_fails_once_is_tried_again_on_the_old_agents_pane(self):
        for solo in (False, True):
            with self.subTest(solo=solo), mock.patch.object(Run, "solo", solo):  # a sweep or a planning run, whose step agent has the one pane
                self.setUp()
                run = self.begin("implement")
                self.assertEqual(run.step_pane == "", solo)
                old, tried, close = run.step_pane or run.pane, [], self.tools.close_pane
                panes = iter(["p7", "p8", "p9"])
                self.tools.split = lambda pane, path: next(panes)

                def closes(pane):
                    tried.append(pane)
                    if len(tried) == 1:
                        raise ToolError("herdr close failed")
                    close(pane)

                self.tools.close_pane = closes
                run = self.ends(run)
                self.assertEqual((run.status, run.phase, tried, self.ruled()), ("running", "prompted", [old, old], [("implement", "no report")]), run.reason)

    def test_a_close_that_fails_after_a_report_still_parks_with_the_failure(self):
        run = self.begin("implement")
        with mock.patch.object(self.tools, "close_pane", side_effect=ToolError("herdr close failed")):
            run = self.finish_agent(run, run.step_agent, "implement")
        self.assertEqual((run.status, run.reason, self.ruled()), ("parked", "implement failed: herdr close failed", []))

    def test_a_tick_that_dies_before_the_new_agent_starts_leaves_it_to_the_next(self):
        for step, how, words in (("tasks", self.ends, NO_REPORT), ("implement", self.overruns, OUT_OF_TIME)):
            with self.subTest(step):
                self.setUp()
                run = self.begin(step)
                prompts = len(self.tools.prompts)
                with mock.patch.object(self.engine, "_prompt_agent", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                    how(run)
                self.engine = self.fresh_engine()
                for _ in range(2):
                    self.engine.advance(self.engine.store.load("repo", "DE-1"))
                self.assertEqual(len(self.tools.prompts), prompts + 1)
                self.assertIn(words, self.tools.prompts[-1][1])

    def test_a_run_file_of_an_older_workshop_gets_the_rules(self):
        run = self.begin()
        path = next(p for p in self.engine.store.root.rglob("*.json") if "prompted_with" in p.read_text(encoding="utf-8"))
        saved = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps({name: value for name, value in saved.items() if name not in ("restarted", "ruled")}), encoding="utf-8")
        run = self.ends(self.engine.store.load("repo", "DE-1"))
        self.assertEqual((run.status, run.ruled), ("running", {"tasks:no report": 1}))

    def test_each_rule_works_once_for_a_step_whatever_retries_come_between(self):
        pick = random.Random(1219)
        for turn in range(40):
            self.setUp()
            run = self.begin(step := pick.choice(["tasks", "implement", "qa"]))
            did = []
            for _ in range(pick.randint(2, 7)):
                if run.status == "parked":
                    did.append(person := pick.random() < 0.5)
                    run = self.engine.retry(run, pick.choice(["", "Try it."]), person=person)
                self.now = max(self.now, run.wake_at)
                run = self.engine.advance(run)
                did.append(how := self.dies if step == "qa" else self.ends if step == "tasks" else pick.choice([self.ends, self.overruns]))
                run = how(run)
            with self.subTest(turn=turn, step=step, did=did):
                self.assertEqual(len(self.ruled()), len(set(self.ruled())))
                self.assertEqual({f"{at}:{rule}": 1 for at, rule in self.ruled()}, run.ruled)

    def test_each_stop_an_old_rule_took_it_still_takes_with_the_same_wait(self):
        pick, texts, took = random.Random(1219), [*parked(), *RAW, ("qa ran past its time limit. See r.", "broken"), ("Copilot hasn't reviewed the draft after 9 minutes.", "broken")], set()
        self.assertEqual({rule.name: rule.wait for rule in rules.RULES if rule.name in OLD_RULES}, OLD_WAITS)
        run = self.begin()
        for turn in range(6000):
            text, code = pick.choice(texts)
            reason = filled(text, pick)
            step = {"id": pick.choice(["implement", "qa", "ai-review", "ci"]), "kind": pick.choice(["agent", "agent", "command", "gate", "ci", "copilot", "draft_pr"]), "fresh": pick.random() < 0.7, "interactive": pick.random() < 0.1}
            run.check_of, run.phase = pick.choice(["", "", "", "DE-0"]), pick.choice(["", "prompted", "asked"])
            run.ruled = {f"{step['id']}:{name}": 1 for name in RETRIES if pick.random() < 0.1}
            report, ask = self.kept() / f"{step['id']}.md", self.kept() / "ask.md"
            for path in (report, ask):
                path.unlink(missing_ok=True)
                if pick.random() < 0.3:
                    path.write_text("x", encoding="utf-8")
            old, new = old_rule_for(self.engine, run, step, reason, code), self.engine._rule_for(run, step, reason, code)
            with self.subTest(turn=turn, reason=reason, step=step):
                if old or not new:
                    self.assertEqual(new, old)
                else:
                    self.assertTrue(new.name in NEW_RULES or new == rules.TIME and step["id"] == "implement" and report.exists())
                if step["kind"] == "gate" or step["interactive"] or run.check_of:
                    self.assertIn(new, (None, rules.QUIET) if step["interactive"] and not run.check_of else (None,))
            took.add(old and old.name)
        self.assertEqual(took, {None, *OLD_RULES})


class OnlyItsOwnStop(unittest.TestCase):
    def test_a_rule_takes_a_stop_only_where_the_code_and_the_text_both_match(self):
        pick, words = random.Random(1219), OLD_RULES | NEW_RULES
        texts = [*parked(), *RAW, *WAITS]
        for kept in ("Rejected at", "adds or changes hooks", "looks like a secret", "someone else has pushed"):  # a gate, changed hooks, a secret and a push
            found = [text for text, _ in texts if kept in text]
            self.assertTrue(found, kept)
            self.assertEqual({rules.match(filled(text, pick), code) for text in found for code in CODES}, {None}, kept)
        for text, _ in texts * 5:
            reason = filled(text, pick)
            for code in CODES:
                with self.subTest(reason=reason, code=code):
                    wanted = next((name for name, start in words.items() if code == RETRIES[name][0] and re.match(start, reason)), None)
                    rule = rules.match(reason, code)
                    self.assertEqual(rule and rule.name, wanted)


if __name__ == "__main__":
    unittest.main()
