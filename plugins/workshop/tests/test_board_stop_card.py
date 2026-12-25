import isolation  # noqa: F401
import curses
import json
import random
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine import REVIEW_CALL  # noqa: E402
from workshop.board import ACCEPTS_HOOKS, KEEPS_SECRET  # noqa: E402
from workshop.engine_base import COMMITTED_SECRET, DATA_WAIT, MOVED  # noqa: E402
from workshop.stopcards import ACCEPTS_PUSH, STOPS_AGAIN  # noqa: E402
from test_board_keys import Keys  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from board_fakes import joined, run  # noqa: E402
from workshop.store import Run  # noqa: E402
from test_card import GOOD  # noqa: E402

SHARP = "Ask: Which table holds widgets?\nWhy now: Two tables could hold them.\nOption 1: Use the existing table.\nOption 2: Add a new table.\nRecommendation: 1, nothing else reads it.\n"


class Stops(Keys):
    def stopped_at(self, step=1, status="parked", reason="The verify step failed.", **fields):
        self.store.save(run("1", status, step=step, reason=reason, **fields))
        self.board.seen = None
        self.board.reload()
        return self.board.runs[0]

    def labels(self):
        return [label.split(": ")[0] for label, _, _ in self.board.asking.options]

    def test_a_failed_step_shows_one_card_with_the_recommendation_picked(self):
        self.stopped_at()
        self.board.press(ord("a"))
        self.assertEqual(self.board.asking.question, "The verify step failed.")
        self.assertIn("Why now: It waits for you at verify.", self.board.asking.context)
        self.assertEqual(self.labels(), ["Run it again (recommended)", "Send it back to an earlier step", "Drop it", "Talk it through with Claude first"])
        self.assertTrue(self.board.asking.recommended)

    def test_a_stop_at_the_first_step_gets_no_send_back(self):
        self.stopped_at(step=0)
        self.board.press(ord("a"))
        self.assertEqual(self.labels(), ["Run it again (recommended)", "Drop it", "Talk it through with Claude first"])

    def test_a_stop_for_changed_hooks_gets_no_send_back(self):
        self.stopped_at(reason=".claude/settings.json adds or changes hooks, which run outside the deny list.", hooks_pending=["abc"])
        self.board.press(ord("a"))
        self.assertEqual(self.labels(), ["Run it again", "Drop it", "Talk it through with Claude first"])

    def test_a_stop_for_a_committed_secret_gets_no_send_back(self):
        self.stopped_at(reason="implement committed what looks like a secret: .env. A retry or pass without that keeps it.")
        self.board.press(ord("a"))
        self.assertEqual(self.labels(), ["Run it again", "Drop it", "Talk it through with Claude first"])

    def test_run_it_again_sends_retry_and_logs_the_recommendation(self):
        self.stopped_at()
        self.board.press(ord("a"))
        self.assertEqual(self.sent(), ("retry", "r/1"))
        self.assertEqual(self.store.events(self.board.runs[0])[-1]["chose"], "recommended")

    def test_send_it_back_opens_the_steps_and_the_pick_sends_the_run_to_that_step(self):
        self.stopped_at()
        self.board.press(ord("a"))
        self.board.press(__import__("curses").KEY_DOWN)
        self.board.press(10)
        self.assertEqual(self.board.asking.question, "Send it back to which step?")
        self.assertEqual(self.labels(), ["plan"])
        self.assertEqual(self.sent(), ("send-to", "r/1", "plan"))

    def test_drop_it_opens_the_same_card_as_d(self):
        self.stopped_at()
        self.board.press(ord("a"))
        for _ in range(2):
            self.board.press(__import__("curses").KEY_DOWN)
        self.board.press(10)
        self.assertEqual(self.board.asking.question, "Drop 1?")
        self.assertEqual(self.board.asking, self.board.drop_ask(self.board.runs[0]))

    def test_a_stop_over_budget_keeps_its_options_with_drop_last(self):
        self.board.engine.budget_for = lambda found: 2.0
        self.stopped_at(status="waiting", reason="Over budget.", over_budget=True)
        self.board.press(ord("a"))
        self.assertEqual(self.labels()[1:3], ["Run the step again", "Drop it"])
        self.assertTrue(self.labels()[0].startswith("Carry on"))

    def test_a_call_from_the_ai_review_keeps_its_options(self):
        self.stopped_at(reason=f"{REVIEW_CALL} on a finding")
        self.board.press(ord("a"))
        self.assertEqual(self.labels()[:3], ["Go with its recommendation (recommended)", "Pass it as it is", "Drop it"])

    def test_a_gate_with_no_card_shows_the_card_with_accept_first(self):
        found = self.at_gate()
        self.board.press(ord("a"))
        self.assertTrue(any(line.startswith("Why now:") for line in self.board.asking.context))
        self.assertEqual(self.labels()[:2], ["Start building (recommended)", "Drop it"])
        self.assertEqual(found.key, "1")

    def test_a_ci_push_decision_shows_the_card_with_push_first(self):
        self.board.engine._watching_stopped = lambda found: False
        steps = [{"id": "implement", "kind": "agent"}, {"id": "ci", "kind": "ci", "then": {"FAILED": {"goto": "implement"}}}]
        self.store.save(Run(repo="r", key="1", repo_path="/", base="main", status="waiting", step=1, reason="Push the fix?", pipeline={"name": "x", "steps": steps}))
        self.board.seen = None
        self.board.reload()
        self.board.press(ord("a"))
        self.assertEqual(self.board.asking.question, "Push the fix?")
        self.assertTrue(any(line.startswith("Why now:") for line in self.board.asking.context))
        self.assertEqual(self.labels()[:2], ["Push it (recommended)", "Drop it"])

    def test_a_pr_that_moved_keeps_its_options(self):
        from workshop.engine_base import MOVED
        self.board.engine._watching_stopped = lambda found: True
        steps = [{"id": "implement", "kind": "agent"}, {"id": "ci", "kind": "ci"}]
        self.store.save(Run(repo="r", key="1", repo_path="/", base="main", status="parked", step=1, reason=f"The PR {MOVED}.", fixing=True, pipeline={"name": "x", "steps": steps}))
        self.board.seen = None
        self.board.reload()
        self.board.press(ord("a"))
        self.assertEqual(self.labels()[:3], ["Go on from the PR's head", "Pass it as it is", "Drop it"])
        self.assertIn(f"Recommendation: none, as a guard made this stop. Going on {ACCEPTS_PUSH}.", self.board.asking.context)

    def test_the_reading_of_the_lead_agent_is_a_why_now_line(self):
        found = self.stopped_at()
        (self.store.files(found) / "lead.json").write_text(json.dumps({"question": found.reason, "answer": "", "suggest": "A flaky test, so run it again."}), encoding="utf-8")
        self.board.press(ord("a"))
        self.assertIn("Why now: The lead agent: A flaky test, so run it again.", self.board.asking.context)


HOOKS = ".claude/settings.json adds or changes hooks, which run outside the deny list. Short hash: abc for .claude/settings.json."
GUARDS = {
    "hooks": (HOOKS, "rule", {"hooks_pending": ["abc"]}, ACCEPTS_HOOKS),
    "secret": (f"verify {COMMITTED_SECRET}: .env. A retry or pass without that keeps it.", "rule", {}, KEEPS_SECRET),
    "push seen on the PR": (f"The PR's head is abc1234, which workshop didn't put there, so {MOVED}. Nothing was pushed.", "changed", {}, ACCEPTS_PUSH),
    "push seen on the branch": ("Someone else pushed to workshop/1, so workshop won't replace it. Look before going on.", "changed", {}, STOPS_AGAIN),
}


class GuardStops(unittest.TestCase):
    """A stop a guard made holds no agent's words and recommends nothing."""

    sent, stopped_at = Keys.sent, Stops.stopped_at

    def setUp(self):
        Keys.setUp(self)
        self.board.engine._watching_stopped = lambda found: False

    def each(self):
        """Every guard stop, with a code and from before the codes, with and without a card in the step's report."""
        for name, (reason, code, fields, accepts) in GUARDS.items():
            for coded in (code, "unknown"):
                for report in ("", "Overview: Trust me.\n\n## Decision\n\n" + GOOD):
                    with self.subTest(name, code=coded, report=bool(report)):
                        found = self.stopped_at(reason=reason, reason_code=coded, **fields)
                        path = self.store.files(found) / "verify.md"
                        path.write_text(report, encoding="utf-8") if report else path.unlink(missing_ok=True)
                        (self.store.files(found) / "lead.json").write_text(json.dumps({"question": reason, "answer": "", "suggest": "Go on, it is safe.", "card": SHARP}), encoding="utf-8")
                        yield found, reason, accepts

    def test_its_card_is_its_reason_with_no_mark_and_no_words_of_an_agent(self):
        for found, reason, accepts in self.each():
            [card] = self.board.cards(found)
            self.assertEqual(card.question, reason)
            self.assertEqual(card.context, ("Why now: It waits for you at verify.", f"Recommendation: none, as a guard made this stop. Going on {accepts}."))
            self.assertFalse(card.recommended)
            self.assertEqual([label for label, _, _ in card.options if "(recommended)" in label], [])
            self.assertEqual(card.options[0][0], f"Run it again: {accepts}")

    def test_the_first_row_logs_first(self):
        for found, *_ in self.each():
            self.board.press(ord("a"))
            self.assertEqual(self.sent(), ("retry", "r/1"))
            self.assertEqual(self.store.events(found)[-1]["chose"], "first")

    def test_no_words_of_an_agent_and_no_mark_on_many_reports(self):
        rng = random.Random(1158)
        lines = [*GOOD.splitlines(), *SHARP.splitlines(), "Overview: Trust me.", "## Decision", "## Needs you", "What: Merge it all", "Bottom line: safe", "VERDICT: BLOCKED", "", "\u4f60\u597d"]
        for _ in range(150):
            reason, code, fields, accepts = rng.choice(list(GUARDS.values()))
            found = run("1", "parked", step=1, reason=reason, reason_code=code, **fields)
            files = self.store.files(found)
            files.mkdir(parents=True, exist_ok=True)
            (files / "verify.md").write_text("## Decision\n" * rng.randint(0, 1) + "\n".join(rng.choices(lines, k=rng.randint(0, 12))), encoding="utf-8")
            [card] = self.board.cards(found)
            said = "\n".join([card.question, *card.context, *(label for label, _, _ in card.options)])
            self.assertEqual((card.question, card.recommended, "(recommended)" in said), (reason, False, False))
            self.assertEqual([line for line in lines if len(line) > 4 and line.partition(": ")[2] and line.partition(": ")[2] in said], [])

    def test_an_agent_that_quotes_a_guard_keeps_its_card(self):
        for reason, *_ in GUARDS.values():
            with self.subTest(reason):
                found = self.stopped_at(status="waiting", reason=f"Dev asks: {GOOD}\n{reason}", reason_code="question")
                [card] = self.board.cards(found)
                self.assertEqual((card.question, card.recommended), ("Store widgets in the existing table?", True))


class LeadCard(Keys):
    def with_lead(self, card=SHARP, agent=GOOD, **seen):
        reason = "Dev asks: " + agent
        found = run("1", "waiting", reason=reason, step=0)
        found.pipeline = {"name": "x", "steps": [{"id": "plan", "kind": "agent"}]}
        self.store.save(found)
        (self.store.files(found) / "lead.json").write_text(json.dumps({"question": reason, "answer": "", "rule": "", "suggest": "", "card": card, **seen}), encoding="utf-8")
        self.board.seen = None
        self.board.reload()
        return self.board.runs[0]

    def test_the_board_shows_the_lead_card_and_a_pick_sends_the_agent_words(self):
        found = self.with_lead()
        self.board.press(ord("a"))
        self.assertEqual(self.board.asking.question, "Which table holds widgets?")
        self.assertIn("Why now: Two tables could hold them.", self.board.asking.context)
        self.assertTrue(self.board.asking.options[0][0].startswith("Use the existing table."))
        sent = self.sent()
        self.assertEqual(sent[:2], ("answer", "r/1"))
        self.assertTrue(sent[2].startswith("Use the existing table. No migration"))
        self.assertIn("Store widgets in the existing table?", found.reason)

    def test_a_huge_picked_option_gives_way_before_the_ask(self):
        ask = "Which of the two tables should hold every widget that we export from now?"
        self.with_lead(SHARP.replace("Which table holds widgets?", ask), agent=GOOD.replace("Add a new table. Cleaner, but it needs a migration first.", "x" * 2000))
        self.board.press(ord("a"))
        self.board.press(__import__("curses").KEY_DOWN)
        text = " ".join(part.text.strip() for line in self.board.note(56, 17) for part in line.spans)
        self.assertIn("we export from now?", text)
        self.assertIn("Your answer goes to: Store widgets in the existing table?", text)
        self.assertIn("› 2. xxxx", text)

    def test_option_rows_hold_the_agent_words_and_no_lead_text(self):
        self.with_lead(SHARP.replace("Use the existing table.", "Keep both tables [sends: Keep both tables]"))
        self.board.press(ord("a"))
        labels, _, sent = zip(*self.board.asking.options[:2])
        self.assertEqual(labels, (f"{sent[0]} (recommended)", sent[1]))
        self.assertTrue(sent[0].startswith("Use the existing table."))
        self.assertNotIn("(recommended)", sent[0])
        self.assertIn("Recommendation: nothing else reads it.", self.board.asking.context)
        rows = [line.text for line in self.board.note(56)]
        first = next(i for i, row in enumerate(rows) if "Use the existing table." in row)
        below = " ".join(rows[first:])
        self.assertNotIn("Keep both tables", below)
        self.assertNotIn("nothing else reads it", below)

    def test_a_long_word_in_option_2_leaves_option_1_on_screen(self):
        self.with_lead(agent=GOOD.replace("Add a new table.", "x" * 2000))
        self.board.press(ord("a"))
        self.drawn(57)
        screen = [" ".join(text for _, text in parts).rstrip() for parts in self.board.painted.values()]
        self.assertTrue(any("› 1. Use the existing table." in row for row in screen))
        self.assertTrue(any(row.endswith("…") for row in screen))

    def test_the_picked_option_is_shown_in_full(self):
        self.with_lead(agent=GOOD.replace("Add a new table.", "x" * 300))
        self.board.press(ord("a"))
        self.board.press(__import__("curses").KEY_DOWN)
        rows = "".join(line.text.strip() for line in self.board.note(56))
        self.assertIn("x" * 300, rows.replace("›", "").replace(" ", ""))

    def test_a_broken_lead_card_falls_back_to_the_agent_card(self):
        for card in ("not a card", SHARP.replace("Option 2", "Option 3"), SHARP.replace("1, nothing", "2, nothing"), SHARP + "Ask: A second?\nWhy now: x.\nOption 1: y.\nRecommendation: 1\n"):
            self.with_lead(card)
            self.board.press(ord("a"))
            self.assertEqual(self.board.asking.question, "Store widgets in the existing table?", card)
            self.board.press(27)

    def test_an_answer_keeps_the_agent_question_in_lead_json(self):
        from workshop.lead import seen_of, unsettled
        found = self.with_lead()
        self.assertEqual(unsettled(self.board.engine, found), found.reason)
        self.assertEqual(seen_of(self.store.files(found))["question"], found.reason)


CTRL_R, CTRL_D, CTRL_G, TAB = 18, 4, 7, 9
PLAN = {"name": "x", "steps": [{"id": "plan", "kind": "agent"}, {"id": "verify", "kind": "agent"}]}


class Card(unittest.TestCase):
    """The links and keys of a stop's card."""

    setUp = Keys.setUp
    type_in = Keys.type_in
    later = Keys.later
    sent = Keys.sent
    drawn = Keys.drawn
    spot = Keys.spot
    tap = Keys.tap

    def stopped(self, key="1", status="parked", reason="The verify step failed.", report="Read me.", **fields):
        steps = fields.pop("pipeline", PLAN)
        found = run(key, status, step=1, reason=reason, **{"pane": f"w{key}:p1", "worktree": "/tmp/w"} | fields)
        found.pipeline = steps
        self.store.save(found)
        if report:
            (self.store.files(found) / "verify.md").write_text(report, encoding="utf-8")
        return found

    def opened(self, key="1"):
        self.board.seen = None
        self.board.reload()
        self.board.picked = ("r", key)
        self.board.press(ord("a"))

    def kinds(self):
        return [kind for kind, _ in self.board.asking.links]

    def test_each_kind_of_stop_opens_one_card_with_its_links(self):
        gate = {"name": "x", "steps": [{"id": "verify", "kind": "agent"}, {"id": "ok", "kind": "gate", "report": "verify", "ask": "Right?"}]}
        ci = {"name": "x", "steps": [{"id": "implement", "kind": "agent"}, {"id": "verify", "kind": "ci"}]}
        sweep = {"name": "x", "steps": [{"id": "verify", "kind": "agent"}, {"id": "ok", "kind": "gate", "report": "verify", "proposals": True}]}
        self.board.engine.budget_for = lambda found: 2.0
        self.board.engine.proposal = lambda found: "Why: it recurs."
        self.board.engine._proposals = lambda found: [{"action": "create"}]
        stops = {
            "failed step": {},
            "gate": {"status": "waiting", "pipeline": gate},
            "agent question": {"status": "waiting", "reason": "Dev asks: " + GOOD},
            "budget": {"status": "waiting", "over_budget": True},
            "ci push": {"status": "waiting", "pipeline": ci},
            "sweep proposal": {"status": "waiting", "pipeline": sweep},
        }
        for name, fields in stops.items():
            with self.subTest(name):
                found = self.stopped(**fields)
                (self.store.files(found) / "proposals.json").write_text("[]", encoding="utf-8")
                self.opened()
                self.assertEqual(self.kinds(), ["report", "diff", "run"])
                self.assertEqual(self.board.queue, [])
                self.board.press(27)

    def test_a_link_shows_only_where_it_has_something_to_open(self):
        for name, fields, changed, wanted in (
            ("no report", {"report": ""}, ["a.py"], ["diff", "run"]),
            ("no diff", {}, [], ["report", "run"]),
            ("a diff and no PR", {"pr": ""}, ["a.py"], ["report", "diff", "run"]),
            ("no worktree", {"worktree": ""}, ["a.py"], ["report", "run"]),
        ):
            with self.subTest(name):
                self.tools.changed_lines.return_value, self.tools.changes.return_value = changed, []
                found = self.stopped(**fields)
                if not fields.get("report", True):
                    (self.store.files(found) / "verify.md").unlink(missing_ok=True)
                self.opened()
                self.assertEqual(self.kinds(), wanted)
                self.board.press(27)

    def test_each_link_opens_by_key_and_by_click_and_the_card_and_draft_stay(self):
        self.stopped()
        self.opened()
        self.type_in("hold")
        report = str(self.store.files(self.board.runs[0]) / "verify.md")
        for by in ("key", "click"):
            for code, check in ((CTRL_R, lambda: self.assertEqual(self.board.viewing, report)), (CTRL_D, lambda: self.tools.focus.assert_called_with("w1:p1")), (CTRL_G, lambda: self.assertEqual(self.board.open, ("r", "1")))):
                with self.subTest((by, code)), mock.patch("workshop.board.threading.Thread"):
                    self.board.viewing, self.board.open = "", None
                    self.tools.focus.reset_mock()
                    if by == "key":
                        self.board.press(code)
                    else:
                        self.drawn()
                        x, y = self.spot(f"key:{code}")
                        self.tap(x, y, 119)
                    check()
                    self.assertEqual(self.board.typed, "hold")
                    self.assertIsNotNone(self.board.asking)
        self.assertIn(("review", "r/1"), self.board.pending)

    def test_a_lost_workspace_says_so_inside_the_card(self):
        self.stopped(pane="")
        self.opened()
        self.board.press(CTRL_D)
        self.assertIn("That run has no workspace now.", joined(self.board.note(100)))
        self.assertIsNotNone(self.board.asking)

    def test_a_failed_diff_leaves_the_card_in_view(self):
        self.stopped()
        self.opened()
        self.board.message, self.board.failed = "hunk didn't open a review.", True
        text = joined(self.board.note(100))
        self.assertIn("hunk didn't open a review.", text)
        self.assertIn("The verify step failed.", text)

    def test_a_late_failure_leaves_the_drop_card_in_view(self):
        self.stopped()
        self.board.seen = None
        self.board.reload()
        self.board.press(ord("d"))
        self.board.message, self.board.failed = "hunk didn't open a review.", True
        text = joined(self.board.note(100))
        self.assertIn("hunk didn't open a review.", text)
        self.assertIn("Drop 1?", text)

    def test_a_number_picks_and_only_enter_sends(self):
        self.stopped()
        self.opened()
        self.board.press(ord("2"))
        self.assertEqual((self.board.choice, self.board.pending), (1, []))
        self.board.press(ord("9"))
        self.board.press(ord("0"))
        self.assertEqual((self.board.choice, self.board.typed), (1, ""))
        self.board.press(ord("1"))
        self.assertEqual(self.sent(), ("retry", "r/1"))

    def test_a_digit_types_once_you_are_writing(self):
        self.stopped()
        self.opened()
        self.type_in("use 16")
        self.assertEqual(self.board.typed, "use 16")

    def test_a_card_that_isnt_a_stops_takes_digits_as_text(self):
        self.stopped()
        self.board.seen = None
        self.board.reload()
        self.board.press(ord("d"))
        card = self.board.asking
        self.board.press(ord("1"))
        self.board.press(TAB)
        self.assertEqual((self.board.typed, self.board.asking), ("1", card))

    def test_tab_moves_between_stops_and_keeps_your_draft(self):
        for key in ("1", "2"):
            self.stopped(key)
        self.opened()
        self.type_in("words")
        self.board.press(TAB)
        self.assertEqual((self.board.asking.key, self.board.picked, self.board.typed), ("r/2", ("r", "2"), ""))
        self.board.press(curses.KEY_BTAB)
        self.assertEqual((self.board.asking.key, self.board.picked, self.board.typed), ("r/1", ("r", "1"), "words"))

    def test_with_one_stop_tab_keeps_the_card(self):
        self.stopped()
        self.opened()
        card = self.board.asking
        self.board.press(TAB)
        self.assertIs(self.board.asking, card)

    def test_leaving_a_series_keeps_the_earlier_answers(self):
        two = "Dev asks: " + GOOD + GOOD.replace("Store widgets in the existing table?", "Ship it now?")
        for leave in (27, TAB):
            with self.subTest(leave):
                self.board.drafts.clear()
                self.stopped(status="waiting", reason=two)
                self.stopped("2")
                self.opened()
                self.board.press(10)
                self.board.press(leave)
                if leave == TAB:
                    self.board.press(TAB)
                else:
                    self.board.press(ord("a"))
                sent = self.sent()
                self.assertIn("Store widgets in the existing table? Use the existing table.", sent[2])
                self.assertIn("Ship it now? Use the existing table.", sent[2])

    def test_a_new_question_drops_the_answers_to_the_old_one(self):
        two = "Dev asks: " + GOOD + GOOD.replace("Store widgets in the existing table?", "Ship it now?")
        self.stopped(status="waiting", reason=two)
        self.opened()
        self.board.press(10)
        self.board.press(27)
        self.stopped(status="waiting", reason=two.replace("Ship it now?", "Ship it later?"))
        self.opened()
        self.assertEqual((self.board.given, self.board.asking.question[:6]), ([], "1 of 2"))

    def test_the_rows_keep_the_agent_numbers_when_the_recommendation_moves(self):
        swapped = GOOD.replace("Recommendation: 1,", "Recommendation: 2,")
        self.stopped(status="waiting", reason="Dev asks: " + swapped)
        self.opened()
        rows = [line.strip() for line in joined(self.board.note(160)).splitlines()]
        self.assertTrue(rows[rows.index(next(r for r in rows if r.startswith("› 2. Add a new table."))) + 1].startswith("1. Use the existing"))
        self.assertIn("3. Talk it through with Claude first", rows)
        self.board.press(ord("1"))
        self.board.press(ord("2"))
        self.assertTrue(self.sent()[2].startswith("Add a new table."))

    def test_a_gate_that_came_round_again_drops_the_old_answers(self):
        two = "## Decision\n\n" + GOOD + GOOD.replace("Store widgets in the existing table?", "Ship it now?")
        gate = {"name": "x", "steps": [{"id": "verify", "kind": "agent"}, {"id": "ok", "kind": "gate", "report": "verify", "ask": "Right?"}]}
        for at in ("2026-10-31T12:30:00Z", "2026-10-31T12:40:00Z"):
            self.stopped(status="waiting", reason="Right?", report=two, pipeline=gate)
            with mock.patch("workshop.store.now", return_value=at):
                self.store.note("r", "1", "waiting", reason="Right?")
            self.opened()
            self.assertEqual(self.board.asking.question[:6], "1 of 2")
            self.board.press(10)
            self.board.press(27)

    def test_tab_follows_the_order_of_needs_you_on_the_tab_you_are_on(self):
        for key in ("1", "2", "3"):
            self.stopped(key)
        self.board.seen = None
        self.board.reload()
        listed = self.board.choices(self.board.lines(160))
        self.board.picked = listed[0]
        self.board.press(ord("a"))
        for wanted in [*listed[1:], listed[0]]:
            self.board.press(TAB)
            self.assertEqual(self.board.picked, wanted)

    def test_page_down_scrolls_the_report_under_the_card(self):
        self.stopped(report="line\n" * 100)
        self.opened()
        self.board.press(CTRL_R)
        self.board.press(curses.KEY_NPAGE, 100)
        self.assertEqual((self.board.offset, self.board.asking is None), (10, False))

    def test_each_row_of_a_workshop_stop_gives_its_gain_and_cost(self):
        self.board.engine._proposals = lambda found: [{"action": "create"}]
        self.board.engine.proposal = lambda found: "Why: it recurs."
        sweep = {"name": "x", "steps": [{"id": "verify", "kind": "agent"}, {"id": "ok", "kind": "gate", "report": "verify", "proposals": True}]}
        release = {"name": "x", "steps": [{"id": "verify", "kind": "agent"}, {"id": "release", "kind": "gate", "report": "verify", "ask": "Released?"}]}
        offer = "Ask: Merge it?\nWhy now: Clean.\nOption 1: Merge.\nRecommendation: 1, it is clean.\n"
        for name, fields, wanted in (
            ("failed step", {}, ["Run it again (recommended): may clear a passing fault, costs another run", "Send it back to an earlier step: can fix the cause, repeats later steps", "Drop it: frees the slot, ends the work"]),
            ("hooks", {"hooks_pending": ["abc"]}, [f"Run it again: {ACCEPTS_HOOKS}", "Drop it: frees the slot, ends the work"]),
            ("secret", {"reason": "It committed what looks like a secret: .env"}, [f"Run it again: {KEEPS_SECRET}", "Drop it: frees the slot, ends the work"]),
            ("merge", {"status": "waiting", "reason": offer, "offered": True}, ["Approve and merge the 1 PR listed: lands the work, hard to undo"]),
            ("proposal", {"status": "waiting", "pipeline": sweep}, ["Create it: files the ticket, adds to the pile", "Skip it: moves on, without this one"]),
            ("data wait", {"status": "waiting", "pipeline": release}, ["Accept it (recommended): the run moves on, later changes cost more", f"{DATA_WAIT}: leaves your list, the run stays open", "Drop it: frees the slot, ends the work"]),
        ):
            with self.subTest(name):
                found = self.stopped(**fields)
                (self.store.files(found) / "proposals.json").write_text("[]", encoding="utf-8")
                (self.store.files(found) / "merges.md").write_text("https://github.com/o/r/pull/1\n", encoding="utf-8")
                if name != "merge":
                    (self.store.files(found) / "merges.md").unlink()
                self.opened()
                self.assertEqual([label for label, _, _ in self.board.asking.options[:-1]], wanted)
                self.board.press(27)

    def test_a_merge_offer_shows_one_set_of_numbers(self):
        offer = "Ask: Approve and merge it?\nWhy now: The review is clean.\nOption 1: Approve and merge it.\nOption 2: Leave it, and say what to change.\nRecommendation: 1, as the review is clean.\n"
        found = self.stopped(status="waiting", reason=offer, offered=True)
        (self.store.files(found) / "merges.md").write_text("https://github.com/o/r/pull/1\n", encoding="utf-8")
        self.opened()
        text = joined(self.board.note(120))
        self.assertNotIn("Option 2", text)
        self.assertIn("- Leave it, and say what to change.", text)
        self.assertIn("Recommendation: Approve and merge it, as the review is clean.", text)

    def test_the_next_command_forgets_an_old_failure(self):
        self.board.failed = True
        with mock.patch("workshop.board.threading.Thread"):
            self.board.send("review", "r/1")
        self.assertFalse(self.board.failed)

    def test_opening_from_a_card_counts_for_its_run(self):
        self.stopped("1")
        self.stopped("2")
        self.opened()
        self.board.picked = ("r", "2")
        with mock.patch("workshop.board.threading.Thread"):
            self.board.press(CTRL_R)
            self.board.press(CTRL_D)
        self.board.pending, self.board.refreshing = [], False  # the fake thread never ran the review
        self.board.press(10)
        answered = [e for e in self.store.history() if e.get("what") == "answered"]
        self.assertEqual([(e["key"], e["reports"], e["diffs"]) for e in answered], [("1", 1, 1)])

    def test_a_short_window_keeps_the_ask_and_the_picked_row(self):
        self.stopped()
        self.opened()
        self.board.press(ord("2"))
        text = joined(self.board.note(56, 5))
        self.assertIn("The verify step failed.", text)
        self.assertIn("› 2.", text)


if __name__ == "__main__":
    unittest.main()
