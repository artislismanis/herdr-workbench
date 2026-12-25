import isolation  # noqa: F401
import contextlib
import json
import random
from unittest import mock

import test_retry_hooks_person
from workshop import boardview, share, stats
from workshop.autoapprove import eligibility
from workshop.board import Board
from workshop.card import spell
from workshop.engine_base import Park
from workshop.features import design_note, diff_rules, focus, ladder, trial
from workshop.pipeline import blocks, load
from workshop.shell import ToolError
from workshop.sources import Comment
from workshop.stopcards import cards
from fakes import Case
from test_delivery_dashboard import frame, panels
from test_retry_hooks_person import BOARD, TERMINAL

CARD = "Ask: Is {0} right?\nWhy now: The review can't tell.\nOption 1: Fix {0} now.\nOption 2: Keep {0}, look again.\n{1}Recommendation: 1, as it is wrong.\n"
FOUND = "## Findings\n\n### F1 needs you: The total is wrong\n\nIn a.py:3.\n\nVERDICT: NEEDS_YOU\n"
WHO = {"terminal": TERMINAL, "board": BOARD, "session": {}}


class Sends(Case):
    """`main` against a real engine."""

    def setUp(self):
        super().setUp()
        (self.root / "config.toml").write_text(f'[repos.repo]\npath = "{self.root}"\n', encoding="utf-8")

    run_main = test_retry_hooks_person.Stopped.run_main

    def at(self, step, status="parked", pipeline="ticket", **fields):
        """A run that stands at this step, or past the last one with none named."""
        run = self.engine.start("repo", "DE-1", self.root, "main", load(pipeline), self.source)
        ids = [one["id"] for one in run.pipeline["steps"]]
        run.step, run.status, run.phase, run.reason = ids.index(step) if step else len(ids), status, "", fields.pop("reason", "It failed.")
        for name, value in fields.items():
            setattr(run, name, value)
        self.engine.save(run)
        return run

    def now_at(self):
        run = self.engine.store.find("repo/DE-1")
        return run.status, run.current["id"] if run.current else ""

    def sent(self):
        return [tuple(e[name] for name in ("step", "by", "sender", "verdict")) for e in self.engine.store.history() if e["type"] == "sent_to"]

    def decided(self):
        """The steps the decision log has as passed by hand."""
        return [e["step"] for e in map(json.loads, (self.root / "state" / "audit.jsonl").read_text(encoding="utf-8").splitlines()) if e["type"] == "passed"]

    def all_of_it(self):
        files = {str(path): path.read_bytes() for path in (self.root / "state").rglob("*") if path.is_file() and path.suffix != ".lock"}
        return files, list(self.source.reports), list(self.tools.started), len(self.tools.prompts)

    def test_back_from_a_gate_a_stop_and_self_review_by_each_kind_of_sender(self):
        stands = {"approve": ("approve", "waiting", "gated"), "qa": ("qa", "parked", "ticket"), "self-review": ("", "done", "gated")}
        for by, who in WHO.items():
            for sender, (step, status, pipeline) in stands.items():
                with self.subTest(by=by, sender=sender):
                    self.setUp()
                    self.at(step, status, pipeline, pr="https://github.com/o/r/pull/9" if not step else "")
                    code, _, err = self.run_main("send-to", "repo/DE-1", "tasks", "Split", "it", **who)
                    self.assertEqual((code, self.now_at(), self.sent()), (0, ("running", "tasks"), [("tasks", by, sender, "REJECTED")]), err)
                    self.assertIn("Split it", (self.kept() / "feedback.md").read_text())
                    before = self.all_of_it()
                    self.assertEqual(self.run_main("send-to", "repo/DE-1", "tasks", "Split", "it", **who)[0], 1)  # the same again acts once
                    self.assertEqual(self.all_of_it(), before)

    def test_forward_leaves_out_the_steps_between_and_says_so(self):
        for step, left in (("ai-review", "proof"), ("proof", "no step")):
            self.setUp()
            self.at("qa")
            code, _, err = self.run_main("send-to", "repo/DE-1", step, "The checks are flaky", **TERMINAL)
            self.assertEqual((code, self.sent()[0]), (0, (step, "terminal", "qa", "PASSED")), err)
            [said] = [text for text in self.source.reports if "Passed qa by hand" in text]
            self.assertIn(f"Sent on to {step}, leaving out {left}. The checks are flaky", said)
            self.assertEqual("proof" in {e.get("step") for e in self.engine.store.history() if e["type"] == "step"}, step == "proof")

    def test_forward_checks_the_step_it_leaves_as_a_pass_does(self):
        self.at("implement", unchecked="base")
        self.tools.secrets = [".env"]
        self.run_main("send-to", "repo/DE-1", "ai-review", **TERMINAL)
        self.assertEqual((self.now_at(), self.sent()), (("parked", "implement"), []))
        self.assertEqual(self.decided(), ["implement"])
        before = self.all_of_it()
        for step in ("qa", "ai-review"):
            code, _, err = self.run_main("send-to", "repo/DE-1", step, **TERMINAL)
            self.assertEqual((code, "has a secret in its commits" in err, self.all_of_it()), (1, True, before), err)
        self.setUp()
        self.at("implement")
        with mock.patch.object(type(self.engine), "_check_rules", side_effect=Park("A diff rule stops this.")):
            self.run_main("send-to", "repo/DE-1", "ai-review", **TERMINAL)
        self.assertEqual((self.now_at(), self.sent()), (("parked", "implement"), []))

    def test_a_step_between_gets_the_guards_and_the_event_of_a_pass(self):
        self.at("qa")
        self.run_main("send-to", "repo/DE-1", "pr-text", "Go on", **TERMINAL)
        self.assertEqual([e["step"] for e in self.engine.store.history() if e["type"] == "passed"], ["qa", "proof", "ai-review"])
        self.assertEqual(self.decided(), ["qa", "proof", "ai-review"])
        rule = diff_rules.Rule("No push by an agent", "refuse", (), ("git push *",))
        for why, fields in (
            ("can't go past ai-review, so nothing was done. ai-review committed", {"unchecked": "base"}),
            ("can't go past ai-review, so nothing was done. ai-review went against", {"rules_from": ["t", 0.0, "implement"]}),
        ):
            with self.subTest(why=why):
                self.setUp()
                self.at("qa", **fields)
                self.tools.secrets, self.tools.commands_run = [".env"], lambda work, since, until: {"call": "git push origin main"}
                before = self.all_of_it()
                with mock.patch.object(diff_rules, "_load", lambda engine, run: [rule]):
                    code, _, err = self.run_main("send-to", "repo/DE-1", "open-pr", "Go on", **TERMINAL)
                self.assertEqual((code, self.all_of_it()), (1, before), err)
                self.assertIn(why, err)

    def test_a_refused_send_says_why_and_changes_nothing(self):
        send, usual = ("send-to", "repo/DE-1"), "Choose from: "
        table = (
            (("tasks", "parked", "gated"), {}, (*send, "implement"), "`workshop approve repo/DE-1`"),
            (("approve", "waiting", "gated"), {}, (*send, "implement", "Go"), "`workshop approve repo/DE-1`"),
            (("approve", "waiting", "gated"), {}, (*send, "tasks"), "Say what to change"),
            (("implement", "parked", "gated"), {}, (*send, "approve", "No"), usual + "tasks, qa"),
            (("ai-review",), {}, (*send, "ci"), "has no PR, which ci needs"),
            (("qa",), {"pr": "https://github.com/o/r/pull/9"}, (*send, "ci"), "can't go past open-pr"),
            (("qa",), {}, (*send, "restack"), usual),
            (("qa",), {}, (*send, "nope", "No"), usual + "tasks, implement, proof, ai-review, pr-text, open-pr"),
            (("qa",), {}, (*send, "Try it again", "tasks"), "The step comes first"),
            (("qa",), {}, (*send, "qa", "Again"), "`workshop retry repo/DE-1`"),
            (("qa",), {"merged_by": "them"}, (*send, "tasks", "No"), usual + "none"),
            (("implement", "running"), {}, (*send, "tasks", "No"), "isn't stopped"),
            (("qa",), {}, ("reject", "repo/DE-1", "No"), 'workshop send-to repo/DE-1 <step> "<note>"'),
            (("qa",), {}, ("retry", "repo/DE-1", "No", "--to", "tasks"), 'workshop send-to repo/DE-1 <step> "<note>"'),
        )
        for stands, fields, argv, why in table:
            with self.subTest(argv=argv, stands=stands):
                self.setUp()
                self.at(*stands, **fields)
                before = self.all_of_it()
                code, _, err = self.run_main(*argv, **TERMINAL)
                self.assertNotEqual(code, 0)
                self.assertIn(why, err)
                self.assertEqual(self.all_of_it(), before)
        self.setUp()
        self.at("qa")
        before = self.all_of_it()
        with mock.patch.object(self.source, "get", side_effect=ToolError("no answer")):
            self.assertEqual(self.run_main("send-to", "repo/DE-1", "tasks", "No", **TERMINAL)[0], 1)
        self.assertEqual(self.all_of_it(), before)

    def test_any_refused_send_changes_nothing(self):
        dice, seen = random.Random(1230), {True: 0, False: 0}
        for turn in range(120):
            self.setUp()
            pipeline = dice.choice(("ticket", "gated"))
            ids = [one["id"] for one in load(pipeline)["steps"]]
            step = dice.choice([*ids, ""])
            gate = step in ("approve", "ci")
            run = self.at(step, "done" if not step else "waiting" if gate else dice.choice(("parked", "running")), pipeline, merged_by=dice.choice(("", "", "", "them")), pr=dice.choice(("", "https://github.com/o/r/pull/9")))
            to, note, before = dice.choice([*ids, "restack", "nope"]), dice.choice(("", "Do it over")), self.all_of_it()
            with self.subTest(turn=turn, step=step, status=run.status, to=to, note=note):
                try:
                    self.engine.send_to(self.engine.store.find("repo/DE-1"), to, note)
                except KeyError:
                    self.assertEqual(self.all_of_it(), before)
                    seen[False] += 1
                else:
                    self.assertEqual(self.sent()[0][0], to)
                    seen[True] += 1
        self.assertGreater(min(seen.values()), 12, seen)

    def test_a_comment_sends_a_stopped_run_and_an_old_form_gets_one_reply(self):
        for text in ("/ai reject Redo it", "/ai retry Redo it --to tasks", "/ai retry --to=tasks", "/ai send-to", "/ai send-to nope Redo it"):
            with self.subTest(text=text):
                self.setUp()
                run = self.at("qa", blocked_at=900.0)
                self.source.said, said = [Comment(901.0, True, "me", text)], len(self.source.reports)
                self.engine.unblock(run)
                self.assertEqual(self.now_at(), ("parked", "qa"))
                self.assertIn("Choose from:" if "nope" in text else "`/ai send-to <step> <note>`", self.source.reports[-1])
                self.source.said = [one for one in self.source.said if one.at > self.engine.store.find("repo/DE-1").blocked_at]
                self.engine.unblock(self.engine.store.find("repo/DE-1"))
                self.assertEqual((len(self.source.reports), self.sent()), (said + 1, []))
        for text, to in (("/ai send-to tasks Split it", "tasks"), ('/ai retry Drop the "--to" flag', "qa")):
            self.setUp()
            self.source.said = [Comment(901.0, True, "me", text)]
            self.engine.unblock(self.at("qa", blocked_at=900.0))
            self.assertEqual([one[:2] for one in self.sent() if one[1] != "check"], [("tasks", "comment")] * (to == "tasks"))
        self.setUp()
        self.source.said = [Comment(901.0, True, "me", "/ai send-to tasks No")]
        self.engine.unblock(self.at("approve", "waiting", "gated", blocked_at=900.0))
        self.assertEqual((self.now_at(), self.sent()), (("waiting", "approve"), []))

    def test_words_at_a_gate_go_where_it_names_or_stop_the_run(self):
        self.at("approve", "waiting", "gated")
        self.assertEqual(self.run_main("send-to", "repo/DE-1", "tasks", "Split it", **TERMINAL)[0], 0)
        self.assertEqual((self.now_at(), self.sent()), (("running", "tasks"), [("tasks", "terminal", "approve", "REJECTED")]))
        shadow = {"type": "shadow", "source": "ai", "step": "approve", "verdict": "APPROVE", "repo": "repo", "key": "DE-1", "at": "2026-01-01T00:00:00Z"}
        self.assertEqual(eligibility([shadow, *self.engine.store.history()], "repo", "ai", 1000.0)[2][-1], "you said no at a gate: DE-1")
        self.setUp()
        run = self.at("approve", "waiting", "gated")
        run.current.pop("then")
        self.engine.save(run)
        self.assertEqual(self.run_main("answer", "repo/DE-1", "Split it", **TERMINAL)[0], 0)
        self.assertEqual((self.now_at(), self.sent()), (("parked", "approve"), []))

    def test_a_fix_at_a_stopped_security_review_goes_to_the_build(self):
        steps = load("ticket")["steps"]
        security = blocks()["security"] | {"id": "security"}
        for option, to in ((0, "implement"), (1, "security")):
            self.setUp()
            with mock.patch.dict(globals(), load=lambda name: {"name": name, "steps": [*steps[:5], dict(security), *steps[5:]]}):
                run = self.at("security", reason=f"security asks: {CARD.format('the path', 'Fixes: 1' + chr(10))}", reason_code="question")
            (self.kept() / "security.md").write_text("## Findings\n\n### F1 blocking: The path is open\n\nVERDICT: CHANGES_NEEDED\n", encoding="utf-8")
            [card] = cards(self.engine, run)
            code, _, err = self.run_main(*spell(card.options[option][1], "repo/DE-1", card.options[option][2]), **BOARD)
            self.assertEqual((code, self.now_at()), (0, ("running", to)), err)
        self.assertEqual(len(list(self.kept().glob("prompt-security-*.md"))), 1)

    def review(self, *fixes):
        """A run whose review stopped for the person, with one card for each mark given."""
        run = self.at("implement", "running")
        run.step, run.phase = run.index_of("ai-review"), ""
        run = self.engine.advance(run)
        found = "\n".join(CARD.format(name, mark) for name, mark in zip(("the total", "the name"), fixes))
        (self.kept() / "ai-review.md").write_text(f"## Decision\n\n{'Overview: Two faults.' if len(fixes) > 1 else ''}\n{found}\n{FOUND}", encoding="utf-8")
        self.tools.statuses[run.step_agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(self.now_at(), ("parked", "ai-review"), run.reason)
        return run

    number = test_retry_hooks_person.Stopped.decision

    def test_a_fix_goes_to_the_build_and_another_look_to_the_review(self):
        ways = {"yes": "yes", "1": "Fix the total now", "2": "Keep the total", "board": "Fix the total now", "recommended": "Agreed"}
        for mark, fixes in (("Fixes: 1\n", {"yes", "1", "board", "recommended"}), ("", set()), ("Fixes: one\n", set()), ("Fixes: 2\n", {"2"})):
            for way, words in ways.items():
                with self.subTest(mark=mark, way=way):
                    self.setUp()
                    self.review(mark)
                    before = len(self.tools.prompts)
                    if way in ("board", "recommended"):
                        [card] = cards(self.engine, self.engine.store.find("repo/DE-1"))
                        _, command, picked = next(one for one in card.options if one[2].startswith(words))
                        code, _, err = self.run_main(*spell(command, "repo/DE-1", picked), **BOARD)
                    else:
                        code, _, err = self.run_main("decide", self.number(), way, **TERMINAL)
                    self.assertEqual((code, self.now_at()), (0, ("running", "implement" if way in fixes else "ai-review")), err)
                    self.assertEqual(len(self.tools.prompts), before + 1)
                    prompt = max(self.kept().glob("prompt-*-*.md"), key=lambda path: path.stat().st_mtime_ns).read_text()
                    self.assertIn("feedback.md" if way in fixes else "answers.md", prompt)
                    if way in fixes:
                        self.assertIn(str(self.kept() / "ai-review.md"), prompt)
                        self.assertIn("Also fix a `needs you` one", prompt)
                        self.assertIn("### F1 needs you", (self.kept() / "ai-review.md").read_text())
                    self.assertIn(words if way != "yes" else "Fix the total now", (self.kept() / ("feedback.md" if way in fixes else "answers.md")).read_text())

    def test_one_fix_of_several_takes_all_the_answers_to_the_build(self):
        for marks, to in ((("Fixes: 1\n", ""), "implement"), (("", "Fixes: 1\n"), "implement"), (("", ""), "ai-review")):
            with self.subTest(marks=marks):
                self.setUp()
                self.review(*marks)
                code, _, err = self.run_main("decide", self.number(), "yes", **TERMINAL)
                self.assertEqual((code, self.now_at()), (0, ("running", to)), err)
                kept = (self.kept() / ("feedback.md" if to == "implement" else "answers.md")).read_text()
                self.assertIn("Fix the total now", kept)
                self.assertIn("Fix the name now", kept)
                self.setUp()
                self.review(*marks)
                self.tools.workshop = mock.Mock()
                board = Board(self.engine, {"repos": {}}, lambda: 1000.0)
                with mock.patch("workshop.board.threading.Thread") as thread:
                    for key in (ord("a"), 10, 10):
                        board.press(key)
                    thread.call_args.kwargs["target"]()
                *sent, words = self.tools.workshop.call_args.args
                self.assertEqual(sent, ["send-to", "repo/DE-1", "implement"] if to == "implement" else ["retry", "repo/DE-1"])
                self.assertEqual(("Fix the total now" in words, "Fix the name now" in words), (True, True), words)

    def test_a_check_logs_the_step_the_sender_and_the_verdict(self):
        run = self.to_verify()
        self.finish_agent(run, run.step_agent, "ai-review", "## Findings\n\n### F1 blocking: It breaks\n\nVERDICT: CHANGES_NEEDED\n")
        self.assertEqual(self.sent(), [("implement", "check", "ai-review", "CHANGES_NEEDED")])
        self.assertEqual([e for e in self.engine.store.history() if e["type"] == "sent_back"], [])


def old_came_back(event):
    """How each reader took a line at 9c37eedf, when `sent_back` was the only name."""
    return event if event["type"] == "sent_back" else None


class Figures(Case):
    """Old and new code agree on old lines, and the same sends as new lines give the same figures."""

    SENDERS = {"qa": "FAILED", "proof": "FAILED", "ai-review": "CHANGES_NEEDED", "security": "CHANGES_NEEDED", "approve": "REJECTED", "self-review": "REJECTED"}

    def log(self, dice):
        """Made-up tickets: what a step did, who sent it back, what a person passed."""
        found = []

        def add(type, key, **fields):
            found.append({"at": f"2026-12-{1 + len(found) // 60 % 28:02}T{len(found) // 60 % 24:02}:{len(found) % 60:02}:00Z", "type": type, "repo": "repo", "key": key, **fields})

        for key in ("DE-1", "2", "3", "4"):
            add("claimed", key)
            for turn in range(1, dice.randint(2, 7)):
                sender = dice.choice(list(self.SENDERS))
                add("step", key, step="implement", state="running", round=turn, model="opus")
                add("spent", key, step="implement", usd=1.5, model="opus", turns=1, tokens_in=1, tokens_out=1, minutes=1)
                add("step", key, step=sender, state="running", round=turn, model="opus", arm=dice.choice(("main", "trial")))
                add("proof", key, hidden_failed=dice.randint(0, 1))
                if dice.random() < 0.3:
                    add("passed", key, step="qa", note="")
                    add("forward", key, step="ai-review", sender="qa")
                add("sent_back", key, step="implement", by=sender, verdict=self.SENDERS[sender])
                add("stepped_up", key, step="implement", by=sender, rung=turn, effort="high", model="opus")
                add("design_note", key, step="implement", by=sender, round=turn)
            if dice.random() < 0.7:
                add("finished", key)
                add("merged", key, pr=f"https://github.com/o/r/pull/{key[-1]}", seconds=60)
        return found

    def written(self, log, new):
        """The log with the lines `new` picks written as `sent_to`. No old line stood for a send forward."""
        for e in log:
            if e["type"] == "sent_back" and new():
                yield e | {"type": "sent_to", "by": "check" if e["verdict"] != "REJECTED" else "board", "sender": e["by"]}
            elif e["type"] != "forward":
                yield e
            elif new():
                yield e | {"type": "sent_to", "by": "board", "verdict": "PASSED"}

    def figures(self, log):
        look = focus.Look(self.engine, {}, None)
        look.now, look.__dict__["events"] = focus.stamp(log[-1]["at"]), log
        look.limits |= {"send_backs": 1, "rework": 0, "growing": 1}
        [expr] = [t["expr"] for p in panels().values() for t in p["targets"] if "sent_back" in t.get("expr", "")]
        return {
            "stats": stats.stats(log),
            "data": stats.stats_data(log),
            "share": share.build(log, "2026-01-01", "2026-12-24", None, None),
            "focus": [list(check(look)) for check in (focus.send_backs, focus.rework, focus.growing)],
            "timeline": [boardview.sent_back([e for e in log if e["key"] == key]) for key in ("DE-1", "2", "3", "4")],
            "trial": trial.rows(log),
            "ladder": ladder.figures(log),
            "design_note": design_note.figures(log),
            "dashboard": sorted(frame(expr, [e | {"ticket": e["key"]} for e in log])[1]),
        }

    def test_the_figures_agree_for_old_new_and_mixed_lines(self):
        run = self.to_verify()
        run.begun = 0.0
        self.engine.save(run)
        (self.kept() / "ai-review.md").write_text("## Findings\n\n### F1 blocking: It breaks\n", encoding="utf-8")
        dice, told = random.Random(1230), set()
        for turn in range(40):
            log = self.log(dice)
            old = list(self.written(log, lambda: False))
            with contextlib.ExitStack() as stack:
                for module in (stats, share, boardview, focus, ladder):
                    stack.enter_context(mock.patch.object(module, "came_back", old_came_back))
                was = self.figures(old)
            told.add(json.dumps([was["data"]["sent_back"], was["focus"], was["ladder"], was["design_note"]], sort_keys=True))
            for name, lines in (("old", old), ("new", self.written(log, lambda: True)), ("mixed", self.written(log, lambda: dice.random() < 0.5))):
                now = self.figures(list(lines))
                for reader in was:
                    with self.subTest(turn=turn, lines=name, reader=reader):
                        self.assertEqual(now[reader], was[reader])
        self.assertGreater(len(told), 30)
