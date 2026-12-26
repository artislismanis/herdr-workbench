"""Each kind of stop takes the commands that fit it: docs/reference/commands.md, Answering a stop."""

import isolation  # noqa: F401
import itertools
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
from workshop.engine_base import MOVED, PLACES, at_gate, fix_step, usual
from workshop.features import asks, catch_up, hold
from workshop.launch import state_root
from workshop.pipeline import load
from workshop.reason_codes import leaked, own_code
from workshop.shell import ToolError
from workshop.sources import Comment
from workshop.stopcards import cards
from workshop.tick import tick
from test_retry_hooks_person import BOARD, TERMINAL

REPO = Path(__file__).resolve().parents[3]
PIPELINES = sorted(path.stem for path in (REPO / "plugins/workshop/pipelines").glob("*.toml"))
STANDS = {
    stops.GATE: ("approve", "wait", "gated", {"reason": "Accept the plan?"}),
    stops.OPEN_GATE: ("approve", "wait", "gated", {"reason": "Release it?"}),
    stops.QUESTION: ("tasks", "wait", "ticket", {"reason": "tasks asks: Which API?"}),
    stops.REVIEW_QUESTION: ("ai-review", "wait", "ticket", {"reason": "ai-review asks: Is it right?"}),
    stops.STEP_QUESTION: ("ai-review", "stop", "ticket", {"reason": "ai-review says BLOCKED.", "reason_code": "question"}),
    stops.PROMPT: ("build", "stop", "ticket", {"reason": "Agent b is waiting for an answer in its pane.", "reason_code": "question", "phase": "prompted"}),
    stops.FAILURE: ("qa", "stop", "ticket", {}),
    stops.EDIT: ("build", "wait", "ticket", {"edit_digest": "abc", "reason": "Apply this diff?"}),
    stops.PAGE: ("", "wait", "analysis", {"reason": "The Principal publishes the page."}),
}
SENT = {"approve": (), "send-to": ("tasks", "No"), "answer": ("Yes",), "retry": ("Go on",), "override": ("Fine",)}
ACTS = ("approve", "send_to", "answer", "retry", "accept", "reject", "wait_on_data", "close_offer")
TEXTS = ("It failed.", "tasks asks: Which API?", "Accept the plan?", "The budget is spent.", "The AI review needs your call.", "someone else has pushed", "", "Push the fix?")
TOOK = {
    stops.GATE: ("send-to",), stops.OPEN_GATE: ("send-to",), stops.QUESTION: (), stops.REVIEW_QUESTION: ("send-to",), stops.PAGE: ("retry", "send-to"),
    stops.FAILURE: ("retry", "override", "send-to"), stops.EDIT: ("retry", "override", "send-to"),
}  # a copy of what each kind took before a stopped step could take an answer


def old_kind(run):
    """A copy of `stops.kind` from before a stopped step could take an answer."""
    if run.stands == "stop":
        return stops.FAILURE
    if run.found_late:
        return stops.QUESTION
    if run.over_budget or own_code(run) in ("budget", "broken"):
        return stops.FAILURE
    if run.edit_digest:
        return stops.EDIT
    if at_gate(run):
        return stops.GATE if usual(run) else stops.OPEN_GATE
    if run.analysing and run.current is None:
        return stops.PAGE
    return stops.REVIEW_QUESTION if fix_step(run) else stops.QUESTION


def took(engine, run):
    """A copy of the old checks: each `retry`, `override` and `send-to <step>` that had an effect at this stop."""
    steps, at, kind = run.pipeline["steps"], run.current or {}, (run.current or {}).get("kind", "")
    retry = not (kind in ("gate", "ci") and run.stands == "wait")
    override = kind in ("agent", "command", "proof") or engine._watching_stopped(run)
    found = [name for name, can in (("retry", retry), ("override", override)) if can and name in TOOK[old_kind(run)]]
    if "send-to" not in TOOK[old_kind(run)] or run.check_of or run.merged_by or run.deployed or at_gate(run) and at.get("proposals"):
        return found
    to = [step["id"] for step in steps[: run.step] if step["kind"] != "gate"] + [usual(run)] * at_gate(run)
    if not at_gate(run) and kind != "gate" and override and not leaked(run):
        for step in steps[run.step + 1 : run.until or None]:
            if step["kind"] == "gate" or step["kind"] in ("ci", "copilot") and not run.pr:
                break
            to.append(step["id"])
            if step["kind"] not in ("agent", "command", "proof"):
                break
    return found + [f"send-to {step}" for step in dict.fromkeys(filter(None, to)) if at_gate(run) or retry and step != at.get("id")]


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
                        gate = kind in (stops.GATE, stops.OPEN_GATE)
                        for name in () if gate and command == "answer" else fit:  # there it names the one command for these words
                            takes = stops.NOTE if name == "send-to" and kind == stops.OPEN_GATE else stops.TAKES[name]
                            self.assertIn(f"`{' '.join(filter(None, ['workshop', name, 'repo/DE-1', takes]))}`", err)

    def test_a_comment_follows_the_table_too_and_settles_no_gate(self):
        for kind, fit in stops.FITS.items():
            for command, words in SENT.items():
                with self.subTest(kind=kind, command=command):
                    self.setUp()
                    run, said = self.stand(kind), len(self.source.reports)
                    before = {name: getattr(run, name) for name in ("stands", "step", "reason", "reason_code")}, len(self.tools.prompts), self.engine.store.events(run)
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

    def test_a_send_to_comment_with_no_step_says_that_it_settles_no_gate(self):
        for kind in (stops.GATE, stops.OPEN_GATE):
            for text in ("/ai send-to", "/ai reject No"):
                with self.subTest(kind=kind, text=text):
                    self.setUp()
                    self.comment(self.stand(kind), text)
                    self.assertIn("A comment settles no gate, so nothing was done.", self.source.reports[-1])
                    self.assertNotIn("answer", self.source.reports[-1])

    def test_a_changed_row_changes_all_four(self):
        with mock.patch.dict(stops.FITS, {stops.FAILURE: ("answer",), stops.QUESTION: ("retry", "override")}):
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
                for run.reason_code in ("question",) if kind in (stops.STEP_QUESTION, stops.PROMPT) else ("", "unknown", "from-later"):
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
        run = self.at(step, dice.choice(("stop", "wait", "wait")), pipeline, blocked_at=900.0, **fields)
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
            self.assertLessEqual(governed, set(stops.takes(self.engine, run)), (turn, kind, run.reason, offered))
            seen[kind] = seen.get(kind, 0) + 1
        self.assertEqual(set(seen), set(stops.FITS))
        self.assertGreater(min(seen.values()), 2, seen)

    def test_no_refused_command_changes_anything(self):
        dice, seen = random.Random(1232), {"terminal": 0, "board": 0, "comment": 0}
        for turn in range(150):
            self.setUp()
            run, way = self.any_stop(dice), dice.choice(list(seen))
            command = dice.choice([one for one in SENT if one not in stops.takes(self.engine, run)])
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
        self.assertEqual(run.stands, "working")
        run.stands, run.reason = "wait", "build asks: Which API?"
        self.engine.save(run)
        before = self.all_of_it()
        code, _, err = self.run_main("approve", "repo/DE-1", **TERMINAL)
        self.assertEqual((code, "a question, which takes no `approve`" in err, self.all_of_it()), (1, True, before), err)

    def test_the_kind_is_read_once_the_lock_is_held(self):
        run, real = self.stand(stops.GATE), cli.take_turn

        def turn(*args, **kwargs):
            run.step, run.stands = run.index_of("build"), "stop"
            self.engine.save(run)
            return real(*args, **kwargs)

        with mock.patch.object(cli, "take_turn", turn):
            code, _, err = self.run_main("approve", "repo/DE-1", **TERMINAL)
        self.assertEqual((code, "a failure, which takes no `approve`" in err, self.now_at()), (1, True, ("stop", "build")), err)

    def test_an_old_card_of_a_question_never_acts_as_another_command(self):
        self.stand(stops.QUESTION)
        before = self.all_of_it()
        code, _, err = self.run_main(*spell("retry", "repo/DE-1", "Use v2"), **BOARD)
        self.assertEqual((code, '`workshop answer repo/DE-1 "<text>"`' in err, self.all_of_it()), (1, True, before), err)

    def test_an_answer_comment_gives_the_agent_the_words_alone_and_needs_some(self):
        run = self.stand(stops.QUESTION)
        self.comment(run, "/ai answer")
        self.assertEqual((self.source.reports[-1].endswith("Nothing was done. Write `/ai answer <text>`."), run.stands), (True, "wait"))
        self.source.said = [Comment(902.0, True, "me", "/ai answer Use v2\nand v3")]
        self.assertEqual(self.engine.unblock(run).stands, "working")
        kept = (self.kept() / "answers.md").read_text(encoding="utf-8")
        self.assertIn("Use v2\nand v3", kept)
        self.assertNotIn("/ai", kept)

    def test_a_refused_comment_leaves_the_tick_to_go_on_to_the_other_runs(self):
        state_root().mkdir(parents=True, exist_ok=True)
        self.engine._ask_file(self.stand(stops.QUESTION)).write_text("Which API?", encoding="utf-8")  # with none, the tick takes it as answered in the pane
        other = self.engine.start("repo", "DE-2", self.root, "main", test_send_to.load("ticket"), self.source)
        other.stands, other.phase, other.reason, other.blocked_at = "stop", "", "It failed.", 900.0
        self.engine.save(other)
        self.source.said = [Comment(901.0, True, "me", "/ai retry Use v2")]
        said = len(self.source.reports)
        with mock.patch.dict(os.environ, {"WORKSHOP_REPOS": str(self.root / "none"), "WORKSHOP_PROMPTS": str(self.root / "none")}):
            for _ in range(2):
                tick(self.engine, {"repos": {}, "max_active": 9})
        self.assertEqual([self.engine.store.find(f"repo/{key}").stands for key in ("DE-1", "DE-2")], ["wait", "working"])
        self.assertEqual(sum("takes no `retry`" in text for text in self.source.reports[said:]), 1)

    def walked(self, pipeline, step, status, **fields):
        """A new run at this state, with what each command needs beside it."""
        self.setUp()
        self.engine.publishers["artifact"] = {"name": "artifact", "lead": True}
        self.source.queued = lambda: []  # read as a queue step is passed
        run = self.at(step, status, pipeline, blocked_at=900.0, **fields)
        (self.kept() / PLACES).write_text("artifact: Spend\n", encoding="utf-8")
        if run.current and run.current.get("proposals"):
            (self.kept() / "proposals.json").write_text('[{"action": "skip"}]', encoding="utf-8")  # an approve that files nothing
            self.engine._report(run, run.pipeline["steps"][run.index_of(run.current["report"])]).write_text("Swept.\n", encoding="utf-8")
        return run

    def named(self, run):
        """Each command a refusal, a choice or a card names at this stop, with each step it can be given."""
        options, _, typed = self.engine.choices(run)
        offered = [typed, *(command for _, command, _ in options)]
        for card in cards(self.engine, run):
            offered += [card.command, *(command for _, command, _ in card.options)]
        offered += re.findall(r"(?:workshop|`/ai) ([a-z-]+)", stops.ways(self.engine, run))
        found = {command for command in offered if command.partition(" ")[0] in stops.TAKES}
        if "send-to" in found:
            found = found - ({"send-to"} if stops.kind(run) != stops.OPEN_GATE else set()) | {f"send-to {step}" for step in self.engine.nameable(run)}
        return sorted(found)

    def test_each_command_a_stop_names_works_there(self):
        sent = {"approve": [], "send-to": ["Do it again"], "answer": ["Yes"], "retry": ["Go on"], "override": ["Fine"], "published": ["artifact", "https://claude.ai/artifact/1"]}
        walked = 0
        for pipeline in PIPELINES:
            ids = [one["id"] for one in load(pipeline)["steps"]]
            for step, status, merged, code in itertools.product([*ids, ""], ("stop", "wait"), ("", "them"), ("", "question")):
                state = (pipeline, step, status, {"merged_by": merged, "reason_code": code})
                run = self.walked(*state[:3], **state[3])
                self.assertTrue(stops.takes(self.engine, run), state)
                for command in self.named(run):
                    with self.subTest(state=state, command=command):
                        self.walked(*state[:3], **state[3])
                        name, _, to = command.partition(" ")
                        code_, _, err = self.run_main(name, "repo/DE-1", *filter(None, [to]), *sent[name], **TERMINAL)
                        self.assertEqual(code_, 0, err)
                        walked += 1
        self.assertGreater(walked, 1000)

    def test_a_command_that_worked_at_a_stop_before_it_took_an_answer_still_works(self):
        dice, seen = random.Random(1257), {}
        for turn in range(500):
            pipeline = dice.choice(PIPELINES)
            step, status = dice.choice([*(one["id"] for one in load(pipeline)["steps"]), ""]), dice.choice(("stop", "stop", "wait"))
            fields = {
                "reason_code": dice.choice(("question", "question", "", "unknown", "budget", "rounds", "broken", "changed")), "reason": dice.choice(list(filter(None, TEXTS))),
                "over_budget": dice.random() < 0.15, "found_late": dice.random() < 0.05, "edit_digest": dice.choice(("", "", "", "abc")), "merged_by": dice.choice(("", "", "", "them")),
                "pr": dice.choice(("", "https://github.com/o/r/pull/9")),
            }
            state = (pipeline, step, status, fields)
            worked = took(self.engine, self.walked(*state[:3], **fields))
            for name in ("retry", "override", "send-to"):
                if not (commands := [one for one in worked if one.partition(" ")[0] == name]):
                    continue
                command, run = dice.choice(commands), self.walked(*state[:3], **fields)
                with self.subTest(turn=turn, state=state, command=command):
                    code, _, err = self.run_main(*spell(command, "repo/DE-1", "Go on"), **TERMINAL)
                    self.assertEqual(code, 0, err)
                    self.assertNotEqual(self.engine.store.find("repo/DE-1"), run)
                at = name, stops.kind(run)
                seen[at] = seen.get(at, 0) + 1
        for name in ("retry", "override", "send-to"):
            for kind in (stops.STEP_QUESTION, stops.FAILURE):
                self.assertGreater(seen.get((name, kind), 0), 5, (name, kind))

    def test_a_stop_that_takes_no_command_names_drop_alone(self):
        for state in (("sweep-docs", "decide", {}), ("gated", "approve", {"merged_by": "them"})):
            with self.subTest(state=state):
                run = self.walked(state[0], state[1], "wait", reason_code="broken", **state[2])
                self.assertEqual((stops.takes(self.engine, run), stops.ways(self.engine, run)), ((), "`workshop drop repo/DE-1`"))
                before = self.all_of_it()
                code, _, err = self.run_main("retry", "repo/DE-1", "Go on", **TERMINAL)
                self.assertEqual((code, "Use `workshop drop repo/DE-1`." in err, self.all_of_it()), (1, True, before), err)
                self.assertEqual(self.engine.choices_data(run), {"options": [], "typed": {}})
                self.assertIn("d on the board drops it", self.engine.explain(run))
                self.assertEqual([(card.options, card.typed, card.command) for card in cards(self.engine, run)], [((), "", "")])
                with self.assertRaisesRegex(ToolError, r"Decision 1 takes no answer\. Run `workshop drop repo/DE-1`\.$"):
                    asks.decide_one(self.engine, {}, "1", asks.run_row(self.engine, run, [], [run], False), "Go on")
                self.assertEqual(self.run_main("drop", "repo/DE-1", **TERMINAL)[0], 0)

    def test_no_agent_reads_an_answer_at_another_kind_of_step(self):
        for status in ("stop", "wait"):
            with self.subTest(status=status):
                self.setUp()
                run = self.at("qa", status, reason_code="question")
                self.assertEqual(stops.kind(run), stops.FAILURE)
                before = self.all_of_it()
                code, _, err = self.run_main("answer", "repo/DE-1", "Yes", **TERMINAL)
                self.assertEqual((code, "takes no `answer`" in err, self.all_of_it()), (1, True, before), err)

    def test_a_held_question_of_a_step_keeps_its_commands(self):
        self.stand(stops.STEP_QUESTION)
        hold.hold(self.engine, ["hold", "repo/DE-1", "Later"])
        run = self.engine.store.find("repo/DE-1")
        self.assertEqual((run.code_before_hold, stops.kind(run), stops.takes(self.engine, run)), ("question", stops.STEP_QUESTION, stops.FITS[stops.STEP_QUESTION]))

    def test_a_gate_with_no_step_to_name_takes_approve_or_a_note_alone(self):
        for state in (("gated", "approve", {"merged_by": "them"}), ("gated", "approve", {"deployed": "preprod"}), ("sweep-docs", "decide", {})):
            with self.subTest(state=state):
                run = self.walked(state[0], state[1], "wait", **state[2])
                before = self.all_of_it()
                code, _, err = self.run_main("send-to", "repo/DE-1", "tasks", "No", **TERMINAL)
                self.assertEqual((code, self.all_of_it()), (1, before), err)
                self.assertIn('takes no step, so nothing was done. Put your note in quotes: `workshop send-to repo/DE-1 "<note>"`', err)
                [card] = cards(self.engine, run)
                options, _, typed = self.engine.choices(run)
                named = {typed, card.command, *(command for _, command, _ in [*options, *card.options])}
                self.assertEqual(named - {"drop-it"}, {"approve", "send-to"})
                self.comment(run, "/ai send-to")
                self.assertIn('A comment settles no gate, so nothing was done. Use `workshop approve repo/DE-1` or `workshop send-to repo/DE-1 "<note>"`.', self.source.reports[-1])

    def test_a_retry_where_someone_else_pushed_is_logged_and_counted_as_one_retry(self):
        self.at("ci", phase="pushed", reason=f"The PR {MOVED}.", reason_code="changed", pr="https://github.com/o/r/pull/9")
        code, _, err = self.run_main("retry", "repo/DE-1", "I looked", **TERMINAL)
        self.assertEqual(code, 0, err)
        events = self.engine.store.history()
        self.assertEqual([(e["type"], e.get("note")) for e in events if e["type"] in ("retried", "answered")], [("retried", "I looked")])
        retried, answered = catch_up.retries_and_answers(events)
        self.assertEqual(([one["why"] for one in retried], answered), (["I looked"], []))

    def test_the_docs_and_the_skill_have_the_same_table(self):
        for page in ("docs/reference/commands.md", "claude/skills/use-workshop/SKILL.md"):
            text = (REPO / page).read_text(encoding="utf-8")
            rows = {kind.strip(): tuple(re.findall("`(.+?)`", commands)) for kind, commands in re.findall(r"^\| ((?:A|a) [^|]+)\|([^|]+)\|", text, re.M)}
            self.assertEqual(rows, stops.FITS, page)


for name in [name for name in dir(test_send_to.Sends) if name.startswith("test_")]:
    setattr(Table, name, None)  # its tests run in test_send_to.py


if __name__ == "__main__":
    unittest.main()
