"""Each kind of stop takes the commands that fit it: docs/reference/commands.md, Answering a stop."""

import isolation  # noqa: F401
import os
import random
import re
import unittest
from pathlib import Path
from unittest import mock

import test_send_to
from workshop import __main__ as cli, stops
from workshop.board import Board
from workshop.card import spell
from workshop.features import hold
from workshop.launch import state_root
from workshop.sources import Comment
from workshop.stopcards import cards
from workshop.tick import tick
from test_retry_hooks_person import BOARD, TERMINAL

REPO = Path(__file__).resolve().parents[3]
STANDS = {
    stops.GATE: ("approve", "waiting", "gated", {"reason": "Accept the plan?"}),
    stops.OPEN_GATE: ("approve", "waiting", "gated", {"reason": "Release it?"}),
    stops.QUESTION: ("tasks", "waiting", "ticket", {"reason": "tasks asks: Which API?"}),
    stops.REVIEW_QUESTION: ("ai-review", "waiting", "ticket", {"reason": "ai-review asks: Is it right?"}),
    stops.FAILURE: ("qa", "parked", "ticket", {}),
    stops.EDIT: ("implement", "waiting", "ticket", {"edit_digest": "abc", "reason": "Apply this diff?"}),
    stops.PAGE: ("", "waiting", "analysis", {"reason": "The Lead publishes the page."}),
}
SENT = {"approve": (), "send-to": ("tasks", "No"), "answer": ("Yes",), "retry": ("Go on",), "pass": ("Fine",)}
ACTS = ("approve", "send_to", "answer", "retry", "accept", "reject", "wait_on_data", "close_offer")
TEXTS = ("It failed.", "tasks asks: Which API?", "Accept the plan?", "The budget is spent.", "The AI review needs your call.", "someone else has pushed", "", "Push the fix?")


class Table(test_send_to.Sends):
    def setUp(self):
        super().setUp()
        self.source.comments = lambda key, since: [one for one in self.source.said if one.at > since]  # as a real source does

    def stand(self, kind, **fields):
        step, status, pipeline, more = STANDS[kind]
        run = self.at(step, status, pipeline, **more | {"blocked_at": 900.0} | fields)
        if kind == stops.OPEN_GATE:
            run.current.pop("then")
            self.engine.save(run)
        return run

    def acted(self, *argv, **who):
        """The acts of the engine that the command line got as far as, and what it said."""
        got = []
        with mock.patch.multiple(self.engine, **{name: (lambda name: lambda run, *args, **kwargs: got.append((name, args)) or run)(name) for name in ACTS}):
            code, _, err = self.run_main(*argv, **who or TERMINAL)
        self.assertEqual((code, bool(got)), (int(not got), not err), err)
        return got, err

    def comment(self, run, text):
        self.source.said = [Comment(901.0, True, "me", text)]
        return self.engine.unblock(run)

    def test_the_command_line_takes_what_the_table_has_and_refuses_the_rest(self):
        for kind, fit in stops.FITS.items():
            for command, words in SENT.items():
                with self.subTest(kind=kind, command=command):
                    self.setUp()
                    self.assertEqual(stops.kind(self.stand(kind)), kind)
                    before = self.all_of_it()
                    got, err = self.acted(command, "repo/DE-1", *words)
                    self.assertEqual((bool(got), self.all_of_it()), (command in fit, before))
                    if not got:
                        self.assertIn(f"stopped at {kind[0].lower()}{kind[1:]}, which takes no `{command}`", err)
                        for name in fit:
                            self.assertIn(f"`{' '.join(filter(None, ['workshop', name, 'repo/DE-1', stops.TAKES[name]]))}`", err)

    def test_a_comment_follows_the_table_too_and_settles_no_gate(self):
        for kind, fit in stops.FITS.items():
            for command, words in SENT.items():
                with self.subTest(kind=kind, command=command):
                    self.setUp()
                    run, said = self.stand(kind), len(self.source.reports)
                    before = {name: getattr(run, name) for name in ("status", "step", "reason", "reason_code")}, len(self.tools.prompts), self.engine.store.events(run)
                    self.comment(run, " ".join(["/ai", command, *words]))
                    run = self.engine.store.find("repo/DE-1")
                    after = {name: getattr(run, name) for name in before[0]}, len(self.tools.prompts), self.engine.store.events(run)
                    if command in fit and kind not in (stops.GATE, stops.OPEN_GATE):
                        self.assertNotEqual(after, before)
                        continue
                    self.assertEqual((after, len(self.source.reports)), (before, said + 1))
                    for name in fit:
                        self.assertIn(f"workshop {name} repo/DE-1" if name not in stops.IN_COMMENTS or "gate" in kind else f"`/ai {name} <", self.source.reports[-1])
                    self.comment(run, " ".join(["/ai", command, *words]))
                    self.assertEqual(len(self.source.reports), said + 1)

    def test_a_changed_row_changes_all_four(self):
        with mock.patch.dict(stops.FITS, {stops.FAILURE: ("answer",), stops.QUESTION: ("retry", "pass")}):
            for kind, takes, refuses in ((stops.FAILURE, "answer", "retry"), (stops.QUESTION, "retry", "answer")):
                with self.subTest(kind=kind):
                    self.setUp()
                    run = self.stand(kind)
                    self.assertTrue(self.acted(takes, "repo/DE-1", "Yes")[0])
                    self.assertIn(f"takes no `{refuses}`", self.acted(refuses, "repo/DE-1", "Yes")[1])
                    board = Board(self.engine, {"repos": {}}, lambda: 1000.0)
                    board.press(ord("a"))
                    [card] = cards(self.engine, run)
                    for ask in (board.asking, card):
                        self.assertEqual(ask.command, takes)
                        self.assertNotIn(refuses, [command for _, command, _ in ask.options])
                    self.comment(run, f"/ai {refuses} Yes")
                    self.assertIn(f"takes no `{refuses}`. Nothing was done. Use `/ai {takes} <", self.source.reports[-1])

    def test_the_text_of_a_stop_never_sets_its_kind(self):
        for kind in STANDS:
            self.setUp()
            run = self.stand(kind)
            for run.reason in TEXTS:
                for run.reason_code in ("", "unknown", "from-later"):
                    self.assertEqual(stops.kind(run), kind, (run.reason, run.reason_code))
        self.setUp()
        self.assertEqual(stops.kind(self.stand(stops.QUESTION, reason_code="budget")), stops.FAILURE)

    def test_a_hold_keeps_the_kind(self):
        run = self.stand(stops.QUESTION, reason_code="budget")
        hold.hold(self.engine, ["hold", "repo/DE-1", "Later"])
        run = self.engine.store.find("repo/DE-1")
        self.assertEqual((run.code_before_hold, stops.kind(run)), ("budget", stops.FAILURE))

    def any_stop(self, dice):
        """A stop of any kind at any step, with what workshop saves beside one. A third are plain ones, so each kind comes up."""
        if dice.random() < 0.33:
            return self.stand(dice.choice(list(STANDS)), reason=dice.choice(list(filter(None, TEXTS))))
        pipeline = dice.choice(("ticket", "gated", "analysis"))
        ids = [one["id"] for one in test_send_to.load(pipeline)["steps"]]
        step = dice.choice([*ids, ""] if pipeline == "analysis" else ids)
        fields = {
            "reason": dice.choice([*filter(None, TEXTS), f"ai-review asks: {test_send_to.CARD.format('the total', dice.choice(('', 'Fixes: 1' + chr(10))))}"]),
            "reason_code": dice.choice(("", "", "unknown", "question", "budget", "rounds", "broken", "gate", "moved")),
            "edit_digest": dice.choice(("", "", "", "abc")), **dict.fromkeys(("independent", "offered"), dice.random() < 0.1), "over_budget": dice.random() < 0.15, "found_late": dice.random() < 0.1, "merged_by": dice.choice(("", "", "", "them")),
            "deployed": dice.choice(("", "", "", "preprod")), "pr": dice.choice(("", "https://github.com/o/r/pull/9")),
        }
        run = self.at(step, dice.choice(("parked", "waiting", "waiting")), pipeline, blocked_at=900.0, **fields)
        for name in ids:
            self.engine._report(run, run.pipeline["steps"][run.index_of(name)]).write_text(f"## Decision\n\n{test_send_to.CARD.format('the total', dice.choice(('', 'Fixes: 1' + chr(10))))}\n{test_send_to.FOUND}", encoding="utf-8")
        if run.current and dice.random() < 0.5:
            run.current.pop("then", None)
        if run.current and run.current["kind"] == "gate" and dice.random() < 0.2:
            run.current["proposals"] = "proposals.json"
            (self.kept() / "proposals.json").write_text('[{"action": "close", "key":"DE-9", "why": "It is done."}]', encoding="utf-8")
        self.engine.save(run)
        return run

    def test_no_stop_offers_a_command_it_refuses(self):
        dice, seen = random.Random(1231), {}
        for turn in range(200):
            self.setUp()
            run = self.any_stop(dice)
            kind = stops.kind(run)
            options, _, typed = self.engine.choices(run)
            offered = [typed, *(command for _, command, _ in options)]
            for card in cards(self.engine, run):
                offered += [card.command, *(command for _, command, _ in card.options)]
            governed = {command.partition(" ")[0] for command in offered} & set(stops.TAKES)
            self.assertLessEqual(governed, set(stops.FITS[kind]), (turn, kind, run.reason, offered))
            seen[kind] = seen.get(kind, 0) + 1
        self.assertEqual(set(seen), set(stops.FITS))
        self.assertGreater(min(seen.values()), 2, seen)

    def test_no_refused_command_changes_anything(self):
        dice, seen = random.Random(1232), {"terminal": 0, "board": 0, "comment": 0}
        for turn in range(150):
            self.setUp()
            run, way = self.any_stop(dice), dice.choice(list(seen))
            command = dice.choice([one for one in SENT if one not in stops.FITS[stops.kind(run)]])
            words = [dice.choice(TEXTS) or "Yes" for _ in SENT[command]]
            before = self.all_of_it()
            with self.subTest(turn=turn, way=way, kind=stops.kind(run), command=command):
                if way == "comment":
                    self.comment(run, " ".join(["/ai", command, *words]))
                    self.assertEqual(run.blocked_at, 901.0)
                    run.blocked_at = 900.0
                    self.engine.save(run)
                    self.source.reports.pop()
                else:
                    self.assertEqual(self.run_main(command, "repo/DE-1", *words, **BOARD if way == "board" else TERMINAL)[0], 1)
                self.assertEqual(self.all_of_it(), before)
            seen[way] += 1
        self.assertGreater(min(seen.values()), 30, seen)

    def test_the_same_approve_twice_settles_one_gate(self):
        run = self.stand(stops.GATE)
        self.assertEqual(self.run_main("approve", "repo/DE-1", **TERMINAL)[0], 0)
        run = self.engine.store.find("repo/DE-1")
        self.assertEqual(run.status, "running")
        run.status, run.reason = "waiting", "implement asks: Which API?"
        self.engine.save(run)
        before = self.all_of_it()
        code, _, err = self.run_main("approve", "repo/DE-1", **TERMINAL)
        self.assertEqual((code, "a question, which takes no `approve`" in err, self.all_of_it()), (1, True, before), err)

    def test_the_kind_is_read_once_the_lock_is_held(self):
        run, real = self.stand(stops.GATE), cli.take_turn

        def turn(*args, **kwargs):
            run.step, run.status = run.index_of("implement"), "parked"
            self.engine.save(run)
            return real(*args, **kwargs)

        with mock.patch.object(cli, "take_turn", turn):
            code, _, err = self.run_main("approve", "repo/DE-1", **TERMINAL)
        self.assertEqual((code, "a failure, which takes no `approve`" in err, self.now_at()), (1, True, ("parked", "implement")), err)

    def test_an_old_card_of_a_question_never_acts_as_another_command(self):
        self.stand(stops.QUESTION)
        before = self.all_of_it()
        code, _, err = self.run_main(*spell("retry", "repo/DE-1", "Use v2"), **BOARD)
        self.assertEqual((code, '`workshop answer repo/DE-1 "<text>"`' in err, self.all_of_it()), (1, True, before), err)

    def test_an_answer_comment_gives_the_agent_the_words_alone_and_needs_some(self):
        run = self.stand(stops.QUESTION)
        self.comment(run, "/ai answer")
        self.assertEqual((self.source.reports[-1].endswith("Nothing was done. Write `/ai answer <text>`."), run.status), (True, "waiting"))
        self.source.said = [Comment(902.0, True, "me", "/ai answer Use v2\nand v3")]
        self.assertEqual(self.engine.unblock(run).status, "running")
        kept = (self.kept() / "answers.md").read_text(encoding="utf-8")
        self.assertIn("Use v2\nand v3", kept)
        self.assertNotIn("/ai", kept)

    def test_a_refused_comment_leaves_the_tick_to_go_on_to_the_other_runs(self):
        state_root().mkdir(parents=True, exist_ok=True)
        self.engine._ask_file(self.stand(stops.QUESTION)).write_text("Which API?", encoding="utf-8")  # with none, the tick takes it as answered in the pane
        other = self.engine.start("repo", "DE-2", self.root, "main", test_send_to.load("ticket"), self.source)
        other.status, other.phase, other.reason, other.blocked_at = "parked", "", "It failed.", 900.0
        self.engine.save(other)
        self.source.said = [Comment(901.0, True, "me", "/ai retry Use v2")]
        said = len(self.source.reports)
        with mock.patch.dict(os.environ, {"WORKSHOP_REPOS": str(self.root / "none"), "WORKSHOP_PROMPTS": str(self.root / "none")}):
            for _ in range(2):
                tick(self.engine, {"repos": {}, "max_active": 9})
        self.assertEqual([self.engine.store.find(f"repo/{key}").status for key in ("DE-1", "DE-2")], ["waiting", "running"])
        self.assertEqual(sum("takes no `retry`" in text for text in self.source.reports[said:]), 1)

    def test_the_docs_and_the_skill_have_the_same_table(self):
        for page in ("docs/reference/commands.md", "claude/skills/operate-workshop/SKILL.md"):
            text = (REPO / page).read_text(encoding="utf-8")
            rows = {kind.strip(): tuple(re.findall("`(.+?)`", commands)) for kind, commands in re.findall(r"^\| ((?:A|a) [^|]+)\|([^|]+)\|", text, re.M)}
            self.assertEqual(rows, stops.FITS, page)


for name in [name for name in dir(test_send_to.Sends) if name.startswith("test_")]:
    setattr(Table, name, None)  # its tests run in test_send_to.py


if __name__ == "__main__":
    unittest.main()
