"""The retry rules, the Operator and the card read the reason code of a stop, then its text: docs/reference/run-files.md, "What reads the reason code"."""

import isolation  # noqa: F401
import random
import re
import unittest
from unittest import mock

import test_engine_reviews
import test_lead
import test_note
from fakes import Case, stacked_on_a_conflict
from test_stop_figures import WAITS, filled, held
from workshop import lead, learn, rules, tick
from workshop.engine_base import _at_cap, _sorts_findings
from workshop.features import hold
from workshop.reason_codes import BY_CODE, CODES, ON_HOLD, RETRIES, UNKNOWN
from workshop.shell import ToolError
from workshop.store import Run

RETHINK, AGAIN = ("Rethink the approach", "rethink", ""), ("Run it again", "retry", "")
# Copies of what the readers matched before the codes.
OLD_RULES = {
    "agent gone": r"Agent \S+ has gone, so ",
    "time limit": r"\S+ ran past its time limit\. ",
    "Copilot": r"Copilot hasn't reviewed the draft after ",
    "CI pending": r"CI hasn't finished after ",
    "GitHub": r"(?si)\S+ failed: gh \S+ failed: .*(HTTP 50[234]\b|connection (timed out|reset)|i/o timeout|TLS handshake timeout)",
    "quiet": r"Agent \S+ showed nothing new for ",
    "API error": r"\S+ finished without writing \S+, as its last turn ended on a passing API error: ",
}
NEW_RULES = {"process died": r"qa process died without an exit code\. ", "no report": r"\S+ finished without writing \S+\.\Z"}
OLD_PERSON = ("Rejected at", "trust prompt", "is waiting for an answer in its pane", "someone else has pushed", "it has commits that aren't merged", "is checked out in", "changed tracked files", "still says", "bad diffs for protected files", "failed twice on one premise", "CI still fails", "Copilot left", "Copilot threads still open", "couldn't move onto the PR below", "hit a conflict again", "nothing to sit on", "A conflict needs your call", "The AI review needs your call", "isn't merged into this branch", "watch: three pushes", "which run outside the deny list", "looks like a secret", "the diff rules", "preflight failed", "preflight didn't finish", "preflight process died", "changed files, which would land in the PR", "which git reads in place of the branch on origin")
NEW_PERSON = ("is read-only but changed files",)
RAW = [("open-pr failed: gh pr failed: HTTP 502: Bad Gateway", "broken"), ("tasks finished without writing tasks.md, as its last turn ended on a passing API error: x", "report"), ("qa process died without an exit code. See qa.md.", "broken"), ("tasks finished without writing tasks.md.", "report")]


def old_cap(run):
    return _sorts_findings(run.current) and bool(re.match(r"\S+ still says \S+ after \d+ rounds\.", run.reason)) and run.reason.startswith(run.current["id"])


def old_choices(run):
    if run.current["kind"] == "ci" and "someone else has pushed" in run.reason:
        return "Go on from the PR's head"
    if run.reason.startswith("The AI review needs your call"):
        return "Go with its recommendation"
    return RETHINK[0] if old_cap(run) else AGAIN[0]


class Reviewed(unittest.TestCase):
    """A run of a builder and the two shipped reviewers."""

    setUp, finish, stop = (getattr(test_engine_reviews.RoundCap, name) for name in ("setUp", "finish", "stop"))

    def at(self, step, reason, code, stands="stop", kept="", **fields):
        steps = [*self.run.pipeline["steps"], {"id": "ci", "kind": "ci"}]
        place = next(n for n, one in enumerate(steps) if one["id"] == step)
        return Run("r", "1", "/x", "main", {"name": "x", "steps": steps}, step=place, stands=stands, reason=reason, reason_code=code, code_before_hold=kept, phase="pushed", **fields)

    def first(self, run):
        return self.engine.choices(run)[0][0][0]

    def test_each_stop_in_the_source_with_its_code_is_read_as_before(self):
        pick, ruled, found = random.Random(1226), set(), [*(one for one in held() if one[1] != "failed" or not one[0].startswith("CI hasn't finished")), *RAW]
        for text, code in found * 3:
            for step in ("build", "ai-review", "security", "ci"):
                said = re.sub(r"^1\b", step, text).replace("still says 1 after 1 rounds", "still says CHANGES_NEEDED after 1 rounds")
                run = self.at(step, filled(said, pick), code)
                with self.subTest(code=code, step=step, said=run.reason):
                    rule = rules.match(run.reason, code)
                    old = next((name for name, words in (OLD_RULES | NEW_RULES).items() if re.match(words, run.reason)), None)
                    self.assertEqual(rule and rule.name, None if code == UNKNOWN else old)
                    ruled.add(rule and rule.name)
                    self.assertEqual(lead.stopped(run), "" if any(word in run.reason for word in OLD_PERSON + NEW_PERSON) else run.reason)
                    self.assertEqual(lead.at_cap(run), step == "ai-review" and run.reason.startswith("ai-review still says CHANGES_NEEDED after "))
                    self.assertEqual((_at_cap(run), self.first(run)), (old_cap(run), old_choices(run)))
        self.assertEqual(ruled, {None, *OLD_RULES, *NEW_RULES})
        for text, code in WAITS:
            run = self.at("build", text, code, "wait")
            self.assertEqual(lead.question(run), "" if "The settings refused the agent" in text else text)

    def test_a_rule_needs_its_code_and_its_text(self):
        texts = {name: next(text for text, _ in [*held(), *RAW] if re.match(words, text)) for name, words in (OLD_RULES | NEW_RULES).items()}
        for name, text in texts.items():
            for code in CODES:
                with self.subTest(name, code=code):
                    rule = rules.match(text, code)
                    self.assertEqual(rule and rule.name, name if code == RETRIES[name][0] else None)
                    self.assertIsNone(rules.match("Said another way.", code))

    def test_no_text_or_step_lets_the_lead_agent_retry_a_cap_or_a_gate(self):
        pick, texts = random.Random(1226), [text for text, _ in [*held(), *RAW]] + ["Said another way.", "", "é\n"]
        for turn in range(500):
            code, on_hold = pick.choice(["rounds", "gate"]), pick.random() < 0.3
            run = self.at(pick.choice(["build", "ai-review", "security", "ci"]), filled(pick.choice(texts), pick), ON_HOLD if on_hold else code, kept=code if on_hold else "")
            with self.subTest(turn=turn, code=code, said=run.reason):
                self.assertEqual(lead.stopped(run), "")

    def test_new_wording_goes_by_the_code(self):
        said = "Said another way."
        for code in CODES:
            with self.subTest(code):
                self.assertEqual(lead.stopped(self.at("build", said, code)), "" if code in ("rounds", "gate") else said)
                self.assertEqual(lead.question(self.at("build", said, code, "wait")), "" if code == "denied" else said)
                self.assertEqual([self.first(self.at(step, said, code)) for step in ("build", "ai-review", "security")], [AGAIN[0], *[(RETHINK if code == "rounds" else AGAIN)[0]] * 2])
                self.assertEqual(lead.at_cap(self.at("ai-review", said, code)), code == "rounds")
        quoted = "qa failed. It still says CHANGES_NEEDED after 2 rounds."
        self.assertEqual((_at_cap(self.at("ai-review", quoted, "failed")), lead.stopped(self.at("build", quoted, "failed"))), (False, ""))

    def test_a_stop_with_no_code_of_its_own_offers_what_its_text_gives(self):
        cap, moved, call = "security still says CHANGES_NEEDED after 2 rounds. See r.", "The PR's head is a, so someone else has pushed. Look.", "The AI review needs your call. See r."
        for code, kept in ((UNKNOWN, ""), (ON_HOLD, ""), (ON_HOLD, UNKNOWN)):
            with self.subTest(code=code, kept=kept):
                self.assertEqual([self.first(self.at(step, text, code, kept=kept)) for step, text in (("security", cap), ("ci", moved), ("ai-review", call), ("ai-review", cap))], [RETHINK[0], "Go on from the PR's head", "Go with its recommendation", AGAIN[0]])
                self.assertEqual([lead.at_cap(self.at("ai-review", text, code, kept=kept)) for text in (cap.replace("security", "ai-review"), cap, call)], [True, False, False])
                self.assertIsNone(rules.match("Agent a has gone, so x.", code))
        self.assertEqual([self.first(self.at(step, text, "broken")) for step, text in (("security", cap), ("ci", moved), ("ai-review", call))], [AGAIN[0]] * 3)

    def test_a_review_at_its_cap_in_new_wording_takes_the_rethink_on_hold_or_not(self):
        for step in ("ai-review", "security"):
            for held in (False, True):
                with self.subTest(step, held=held):
                    self.setUp()
                    self.stop(step)
                    self.run.reason = "Said another way."
                    self.engine.save(self.run)
                    if held:
                        hold.hold(self.engine, ["hold", "r/1", "Design is open"])
                        run = self.engine.store.load("r", "1")
                        self.assertEqual((run.reason_code, run.code_before_hold, self.engine.choices(run)[0]), (ON_HOLD, "rounds", [RETHINK, AGAIN]))
                        hold.hold(self.engine, ["hold", "off", "r/1"])
                    run = self.engine.store.load("r", "1")
                    self.assertEqual((run.reason_code, self.engine.choices(run)[0]), ("rounds", [RETHINK, AGAIN]))
                    self.assertEqual(self.engine.rethink(run).current["id"], "build")

    def test_bad_diffs_at_a_review_stay_yours_even_with_fix_on(self):
        self.engine.acts = frozenset({"fix"})
        self.finish("build", "Done\n")
        for _ in range(self.run.edit_rounds + 1):
            (self.files / "protected-edit.md").write_text("no")
            self.tools.statuses[self.run.step_agent] = "idle"
            self.run = self.engine.advance(self.run)
        self.assertEqual((self.run.stands, self.run.current["id"], self.run.reason_code), ("stop", "ai-review", "rounds"))
        self.assertEqual((lead.capped(self.engine, self.run), lead.stopped(self.run), self.engine.choices(self.run)[0]), ("", "", [AGAIN]))


class OneRetry(Case):
    claude = test_lead.Lead.claude

    def test_new_wording_with_the_same_code_wins_no_second_retry(self):
        for code in BY_CODE.keys() - {"rounds", "gate"}:
            with self.subTest(code):
                self.setUp()
                self.calls, self.tagged, self.reply = [], [], {"retry": True, "why": "It looks passing."}
                self.tools.claude, run = self.claude, self.start()
                for reason, stops, looks in (("It broke.", code, 1), ("Said another way.", code, 1), ("Said another way.", "broken", 2)):
                    self.engine._park(run, reason, stops)
                    self.engine.save(run)
                    run = lead.look_stopped(self.engine, run, {})
                    self.assertEqual((run.stands, len(self.calls)), ("stop" if reason != "It broke." and stops == code else "working", looks))
                self.assertEqual(lead.seen_of(self.engine.store.files(run))["retried"], [f"tasks:{learn._kind('', code)}", "tasks:other"])


class Noted(test_note.Noted):
    def test_a_note_at_the_cap_leaves_the_rethink_and_a_high_risk_run_to_the_text(self):
        for risk, ends in (("high", ("stop", "ai-review")), ("low", ("working", "restack"))):
            with self.subTest(risk):
                self.setUp()
                self.build(self.to_build(["tasks", "acceptance-tests", "build", "ai-review"]))
                run = self.load()
                self.engine._park(run, "ai-review still says CHANGES_NEEDED after 2 rounds. See r.", "rounds")
                self.engine.save(run)
                with mock.patch("workshop.work_item_copy.live", side_effect=ToolError("no work item")), self.assertRaises(ToolError):
                    self.leave("--done-line", "1", test_note.NEW)
                hold.hold(self.engine, ["hold", "off", "repo/DE-1"])
                run = self.load()
                self.assertEqual((self.at(), run.reason_code, run.code_before_hold, self.engine.choices(run)[0]), (("stop", "ai-review"), ON_HOLD, "", [RETHINK, AGAIN]))
                self.engine.risk_for = mock.Mock(return_value=risk)
                stacked_on_a_conflict(self, run)
                tick.restack_all(self.engine)
                self.assertEqual(self.at(), ends)


if __name__ == "__main__":
    unittest.main()
