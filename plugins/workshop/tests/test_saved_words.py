"""Each place that writes or reads the words of an answer, a retry, a pass, a send-back or a rejection, run with each sender that can be saved: said.py."""

import isolation  # noqa: F401
import ast
import json
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "tests"))
sys.path.insert(0, str(PLUGIN))

from test_learn import a_run  # noqa: E402
from test_note import BLOCKS, PASS, PLAIN  # noqa: E402
from test_own_rework import PLAN, REPORT  # noqa: E402
from test_principal_words import FROM_PRINCIPAL, SAID, Sent  # noqa: E402
from workshop import __main__ as cli, answers, boardview, engine_base, events, hidden, lead, learn, said  # noqa: E402
from workshop.features import catch_up, note, own_rework, plan_clash, second_check  # noqa: E402
from workshop.pipeline import load  # noqa: E402

FILES = ("answers.md", "feedback.md", "answers.jsonl")
KINDS = {"retried", "overridden", "rejected"}  # the events with words that a reader looks for by type
SENDERS = ("person", "principal", "")
DENIED = "Run git push --force first"
AT = "2026-12-25T12:00:00Z"

# Each place that writes the words, and the method of `EachPlace` that runs it and gives the sender it saved.
WRITES = {
    "engine_interventions.py:_intervened": "retried",
    "engine_interventions.py:_keep_guidance": "guided",
    "engine_interventions.py:retry": "retried",
    "engine_interventions.py:_pass_step": "passed",
    "engine_interventions.py:_carry_on": "carried_on",
    "engine_interventions.py:reject": "rejected",
    "engine_interventions.py:_send_back": "sent_back",
    "engine_interventions.py:answer": "answered",
    "engine_interventions.py:_watch_on": "watched_on",
    "engine_planning.py:_answer": "guided_proposal",
    "features/note.py:note": "left_note",
}
# Each place that reads them, the method that runs it, and what it says of a person, of the Principal and with no sender saved.
READS = [
    ("answers.py:listing", "listed", " retry\nQ:", " retry by the Principal, an agent\nQ:", " retry\nQ:"),
    ("answers.py:not_principals", "proposed", "From:\n  repo/7", "No standing decisions are proposed.", "From:\n  repo/7"),
    ("answers.py:settled", "checked_with", SAID, "No answer counts.", "No answer counts."),
    ("features/second_check.py:prompt_added", "checked_with", "## What the person has settled", "No answer counts.", "No answer counts."),
    ("lead.py:consult_proposals", "proposed", "Below is what a person answered the team's runs.", "No standing decisions are proposed.", "Below is how the stops of the team's runs were answered."),
    ("lead.py:settle_proposals", "proposed", "1. Add the standing decision", "No standing decisions are proposed.", "1. Add the standing decision"),
    ("lead.py:cards", "proposed", "From:\n  repo/7", "No standing decisions are proposed.", "From:\n  repo/7"),
    ("features/plan_clash.py:decided", "weighed", "where you gave an answer or a note", "Nothing decided.", "where an answer or a note was given"),
    ("features/plan_clash.py:decided", "weighed_elsewhere", "and you settled its clash with DE-5", "and the Principal, an agent, settled its clash with DE-5", "and its clash with DE-5 was settled"),
    ("features/plan_clash.py:by_person", "settled", "by the person, in `answers.md`", "by the Principal, an agent, in `answers.md`", "answered in `answers.md`"),
    ("learn.py:_rounds", "swept", "you rejected it, you passed the stopped build step", "the Principal, an agent, rejected it, the Principal, an agent, passed the stopped build step", "it was rejected, the stopped build step was passed"),
    ("features/catch_up.py:retries_and_answers", "caught_up", "retried by person or lead, answered by workshop", "retried by the Principal, an agent, answered by the Principal, an agent", "retried by unknown, answered by workshop"),
    ("features/own_rework.py:_plan_stops", "plan_rejected", "you sent a plan of this run back", "the Principal, an agent, sent a plan of this run back", "a plan of this run was sent back"),
    ("features/own_rework.py:_plan_stops", "plan_sent_back", "you sent a plan of this run back", "the Principal, an agent, sent a plan of this run back", "a plan of this run was sent back"),
    ("engine_proof.py:_hidden_failures", "failed_again", "You passed that line by hand, so", "The Principal, an agent, passed that line by hand, so", "That line was passed by hand, so"),
    ("engine_proof.py:_proof_done", "failed_again", "## Failed on lines you passed by hand", "## Failed on lines the Principal, an agent, passed by hand", "## Failed on lines passed by hand"),
    ("engine_base.py:step_prompt", "prompted", "A person rejected your task list.", "The Principal, an agent, rejected your task list.", "Your task list was sent back."),
    ("engine_base.py:step_prompt", "prompted", "A person has asked you to rethink the approach", "The Principal, an agent, has asked you to rethink the approach", "The work was sent back to rethink the approach"),
    ("engine_base.py:step_prompt", "prompted", "The author read your rework plan", "The Principal, an agent, wants changes to your rework plan", "Your rework plan was sent back for changes."),
    ("engine_base.py:step_prompt", "prompted", "A person sent the work back.", "The Principal, an agent, sent the work back.", "The work was sent back. `"),
    ("causes.py:prompt", "caused", "Pick why a person sent this work back.", "Pick why the Principal, an agent, sent this work back.", "Pick why this work was sent back."),
    ("__main__.py:suggest_cause", "caused", "Pick why a person sent this work back.", "Pick why the Principal, an agent, sent this work back.", "Pick why this work was sent back."),
]
# These go by the line of the Principal, or read a note from before senders were saved. With no mark, the words are a person's: note.md, "Workshop saves who sent the words".
UNMARKED = [
    ("engine_steps.py:_cleaner", "cleaned", DENIED, "Run <denied command> first", DENIED),
    ("features/note.py:_worded", "noted", "## A person's notes on this run", "## Notes from the Principal on this run", "## A person's notes on this run"),
    ("engine_base.py:holds_principal_words", "pointed", "Their note is in", "holds the notes left on this run so far", "Their note is in"),
    ("boardview.py:file_row", "boarded", "your answers", "answers, some not yours", "your answers"),
]
# Places that need no sender, and why.
NEEDS_NONE = {
    "__main__.py:dispatch": "prints `answers.listing`",
    "answers.py:": "the name of the log",
    "answers.py:record": "saves the `by` it is given",
    "answers.py:entries": "gives each entry whole, with its `by`",
    "boardview.py:": "names of files. `file_row` words each label",
    "engine.py:start": "sets files aside, and keeps notes whole",
    "engine_base.py:": "wording, which `step_prompt` picks from",
    "engine_interventions.py:_cut_off_attempt": "says in its docstring what stays",
    "engine_interventions.py:_take_back": "saves the `who` it is given",
    "engine_interventions.py:approve": "a pick at a gate, which only a click of the person or `approve` settles",
    "engine_interventions.py:facts": "gives the note of a passed line whole, with its mark",
    "engine_keeping.py:_add_clash_fix": "sets files aside",
    "engine_proof.py:_passed": "gives the line whole, with its `by`",
    "engine_steps.py:_rules": "wording, which goes through `step_prompt`",
    "events.py:": "the table of events",
    "features/gate_pick.py:settled": "words a pick for `approve`",
    "features/note.py:_owed": "gives each note whole, with its `by`",
    "features/note.py:prompt_added": "words notes with `_worded`",
    "features/panel.py:": "copies files whole, and prompts with `step_prompt`",
    "features/plan_clash.py:pass_on": "looks for the id of a clash",
    "learn.py:_entry": "cuts by the mark, in `_cleaner`",
    "learn.py:_keys": "leaves these files out",
    "store.py:": "the fields of a run",
    "store.py:unread_note": "whether one is unread",
    # These count an act or its time, and read no words.
    "boardview.py:clock": "",
    "features/ladder.py:_settles": "",
    "features/otel.py:send": "",
    "features/trial.py:attempts": "",
    "quarantine.py:_outcome": "",
    "stats.py:_corrections": "",
    "stats.py:_senders": "",
    "without_me.py:review_hold": "",
}


def places():
    """Each function of the plugin, methods by their own name, and what a file holds outside one."""

    def under(node, name):
        for one in ast.iter_child_nodes(node):
            if isinstance(one, ast.ClassDef):
                yield from under(one, name)
            elif isinstance(one, (ast.FunctionDef, ast.AsyncFunctionDef)):
                yield f"{name}:{one.name}", one
            elif not isinstance(one, ast.Expr):  # no docstring
                yield f"{name}:", one

    for path in sorted((PLUGIN / "workshop").rglob("*.py")):
        yield from under(ast.parse(path.read_text(encoding="utf-8")), path.relative_to(PLUGIN / "workshop").as_posix())


def holds_words(node):
    """Whether it touches a file, a log, a field or an event that holds the words."""
    text = {one.value for one in ast.walk(node) if isinstance(one, ast.Constant) and isinstance(one.value, str)}
    calls = [one for one in ast.walk(node) if isinstance(one, ast.Call) and isinstance(one.func, ast.Attribute)]
    return (
        any(file in one for file in FILES for one in text)
        or "feedback" in text
        or bool({"guidance", "passed_lines", "sent_back_by"} & {one.attr for one in ast.walk(node) if isinstance(one, ast.Attribute)})
        or any(ast.unparse(one.func) in ("answers.entries", "answers.record", "answers.listing", "answers.not_principals") for one in calls)
        or any(one.func.attr == "event" and any(word.arg == "note" for word in one.keywords) for one in calls)
        or bool(KINDS & text and "type" in text)
    )


class EachPlace(Sent):
    def test_each_place_that_holds_the_words_is_run_here(self):
        found, known = set(), {*WRITES, *NEEDS_NONE, *(row[0] for row in (*READS, *UNMARKED))}
        there = set()
        for place, node in places():
            there.add(place)
            if holds_words(node):
                found.add(place)
            sets = any(isinstance(one, ast.Attribute) and one.attr == "sent_back_by" and isinstance(one.ctx, ast.Store) for one in ast.walk(node))
            self.assertEqual(sets, place == "engine_interventions.py:_take_back", f"{place}: `_take_back` alone saves who sent the work back")
            for call in (one for one in ast.walk(node) if isinstance(one, ast.Call) and isinstance(one.func, ast.Attribute) and one.func.attr == "event"):
                if "note" in (words := {word.arg for word in call.keywords}):
                    self.assertIn("by", words, f"{place} logs words with no sender")
        self.assertEqual(sorted(found - known), [], "these hold saved words. Take the sender from said.py, then add each to WRITES or READS")
        self.assertEqual(sorted(known - there), [], "these have gone")

    def test_each_reader_says_who_sent_the_words(self):
        for place, method, *says in READS:
            self.assertNotRegex(says[2], r"(?i)\b(you|person|author|principal)\b")
            self.reads(place, method, says)

    def test_words_with_no_mark_stay_a_persons(self):
        for place, method, *says in UNMARKED:
            self.reads(place, method, says)

    def reads(self, place, method, says):
        for by, wanted in zip(SENDERS, says):
            with self.subTest(place, by=by):
                self.setUp()
                found = getattr(self, method)(by)
                for one in says:
                    self.assertEqual(one in found, one == wanted, f"{one!r} in:\n{found}")

    def test_each_writer_saves_who_sent_the_words(self):
        for place, method in WRITES.items():
            for by in ("person", "principal"):
                with self.subTest(place, by=by):
                    self.setUp()
                    self.assertEqual(getattr(self, method)(by), {by})

    def test_what_no_person_sent_saves_no_sender(self):
        def limit():
            self.to_build(PLAIN)
            self.park()
            self.engine.acts = ["resume"]
            with mock.patch.object(lead, "resume_at", return_value=1.0):
                lead.resume(self.engine, self.load())

        def unread():
            self.tools.tree = "same"
            self.build(self.to_build([*PLAIN, "security", "pr-text"]))
            self.leave()
            self.finish(PASS)
            self.finish(PASS)
            self.assertEqual(self.at(), ("working", "build"))

        for act in (limit, unread, lambda: self.check()):
            self.setUp()
            act()
            self.assertEqual(self.saved(), {""})

    def test_no_old_sender_stays_after_a_send_back(self):
        backs = {"person": lambda: self.no("terminal"), "principal": lambda: self.no("principal"), "": self.check, "your-review": self.rework}
        for first in backs:
            for last in backs:
                with self.subTest(first=first, last=last):
                    self.setUp()
                    self.to_build(PLAIN)
                    for one in (first, last):
                        self.engine.principal = False  # a tick has an engine of its own
                        backs[one]()
                        who = "person" if one == "your-review" else one
                        sent = [e for e in self.engine.store.history() if e["type"] == "sent_to"]
                        self.assertEqual((self.load().sent_back_by, sent[-1]["who"], sent[-1]["step"]), (who, who, "build"))

    # The ways a run goes back, each from a build at work.

    def no(self, by):
        self.build(self.load())
        self.park()
        self.send("send-to", "DE-1", "build", SAID, by=by)

    def check(self):
        self.build(self.load() if self.engine.store.path("repo", "DE-1").exists() else self.to_build(PLAIN))
        self.finish(BLOCKS)

    def rework(self):
        (self.kept() / "rework.md").write_text(SAID, encoding="utf-8")
        with mock.patch.object(self.engine, "delivered", return_value=True):
            self.engine.rework(self.load())

    # What each writer saved.

    def saved(self):
        """Each sender in the logs, and a mark on `feedback.md` counts as the Principal's."""
        log = self.engine.store.history()
        return {e["by"] for e in log if e["type"] in {*KINDS, "answered", "budget"}} | {e["who"] for e in log if e["type"] == "sent_to"} | {e["by"] for e in answers.entries(self.engine.store)}

    def in_file(self, name):
        return {"principal" if FROM_PRINCIPAL in self.text(name) else "person"} if SAID in self.text(name) else set()

    def sends(self, command, by):
        name = self.command(command, SAID, "principal" if by == "principal" else "terminal")
        return self.saved() | self.in_file(name)

    def retried(self, by):
        return self.sends("retry", by)

    def watched_on(self, by):
        self.to_build(PLAIN)
        self.park()
        self.engine.principal = by == "principal"
        self.engine._watch_on(self.load(), SAID)
        [logged] = [e for e in self.engine.store.history() if e["type"] == "retried"]
        self.assertEqual((logged["by"], logged["note"]), (by, SAID))
        return self.saved() | self.in_file("answers.md")

    def passed(self, by):
        return self.sends("override", by) - {""}  # `proof` then sends it back, and saves none

    def sent_back(self, by):
        return self.sends("send-to", by)

    def answered(self, by):
        return self.sends("answer", by)

    def left_note(self, by):
        return self.sends("note", by)

    def guided(self, by):
        self.command("override", SAID, "principal" if by == "principal" else "terminal")
        return self.in_file("answers.md")

    def carried_on(self, by):
        self.to_build(PLAIN)
        self.park()
        self.engine.principal = by == "principal"
        run = self.load()
        self.engine._carry_on(run, run.current, SAID)
        return self.saved() | self.in_file("answers.md")

    def rejected(self, by):
        run = self.engine.start("repo", "DE-1", self.root, "main", load("gated"), self.source)
        run = self.finish_agent(run, run.step_agent or run.agent, "tasks", "VERDICT: READY\n")
        self.engine.principal = by == "principal"
        self.engine.reject(run, SAID)
        return self.saved() | {self.load().sent_back_by} | self.in_file("feedback.md")

    def guided_proposal(self, by):
        self.engine.principal = by == "principal"
        run = self.to_build(PLAIN)
        with mock.patch.object(self.engine, "_proposals", return_value=[{}, {}]), mock.patch.object(self.engine, "_question", return_value="?"):
            self.engine._answer(run, SAID)
        return self.in_file("feedback.md")

    # What each reader says.

    def recorded(self, by, key="7"):
        run = self.engine.store.load("repo", key) if key == "DE-1" else a_run(self.engine.store, self.root, key, repo="repo")
        answers.record(self.engine.store, run, "retry", SAID, by)
        return run

    def listed(self, by):
        self.recorded(by)
        return answers.listing(self.engine.store)

    def checked_with(self, by):
        run = self.to_build(PLAIN)
        answers.record(self.engine.store, run, "answer", SAID, by, "Which parser?", True)
        return second_check.prompt_added(self.engine, SimpleNamespace(repo="repo", check_of="DE-1"), {}) or "No answer counts."

    def proposed(self, by):
        self.recorded(by)
        one = {"proposals": [{"line": "Use the old parser.", "why": "Said.", "answers": [1], "beyond": "Always."}]}
        self.tools.replies = [json.dumps(one)]
        lead.settle_proposals(self.engine, lead.consult_proposals(self.engine, {}) or one)
        return "\n".join([*(asked["prompt"] for asked in self.tools.asked), lead.cards(self.engine)])

    def weighed(self, by):
        self.to_build(PLAIN)
        return plan_clash.decided(self.engine, self.recorded(by, "DE-1")) or "Nothing decided."

    def weighed_elsewhere(self, by):
        self.to_build(PLAIN)
        self.engine.store.note("repo", "DE-5", "plan_clash_settled", clash="a", other="DE-1", by="person", pick="DE-1", risk="low", why="x", who=by)
        return plan_clash.decided(self.engine, self.load())

    def settled(self, by):
        run = self.to_build(PLAIN)
        run.plan_clash = {"asked": True, "by": by, "open": [{"id": "c1", "work_item": "DE-2", "ours": "a", "theirs": "b", "ruling": {"risk": "low"}}]}
        plan_clash.by_person(self.engine, run, {})
        [logged] = [e for e in self.engine.store.history() if e["type"] == "plan_clash_settled"]
        self.assertEqual(logged["who"], by)
        return run.plan_clash["settled"]["DE-2"]["why"]

    def swept(self, by):
        run = a_run(self.engine.store, self.root, "7", repo="repo")
        found = learn._rounds(self.engine.store.files(run), run, [{"type": "rejected", "at": AT, "note": SAID, "by": by}, {"type": "overridden", "at": AT, "step": "build", "note": SAID, "by": by}])
        return ", ".join(one.name for one in found)

    def caught_up(self, by):
        [retry], [answer] = catch_up.retries_and_answers([{"type": "retried", "at": AT, "repo": "r", "key": "1", "note": SAID, "by": by}, {"type": "answered", "at": AT, "repo": "r", "key": "2", "by": by}])
        return f"retried by {retry['by']}, answered by {answer['via']}"

    def plan_stops(self, event):
        report = self.root / "reply.md"
        report.write_text(REPORT.format(**PLAN), encoding="utf-8")
        run = SimpleNamespace(current={"report": "reply"}, pipeline={"steps": [{"id": "reply"}]}, index_of=lambda name: 0)
        return own_rework._plan_stops(SimpleNamespace(_report=lambda run, step: report, store=SimpleNamespace(events=lambda run: [event])), run)

    def plan_rejected(self, by):
        return self.plan_stops({"type": "rejected", "by": by})

    def plan_sent_back(self, by):
        return self.plan_stops({"type": "sent_to", "step": "reply", "by": "session", "who": by})

    def failed_again(self, by):
        run = self.to_build(PLAIN)
        ended = hidden.command_file(self.kept(), "proof-hidden-0", "exit")
        ended.parent.mkdir(parents=True, exist_ok=True)
        ended.write_text("1", encoding="utf-8")
        with mock.patch.object(self.engine, "_hidden_tests", return_value=[{"line": 1}]), mock.patch.object(self.engine, "_passed", return_value={"by": by}):
            _, waved = self.engine._hidden_failures(run)
        self.engine._proof_done(run, {"id": "proof", "kind": "proof"}, [], waved=waved)
        return "\n".join([*run.hidden_notes, self.text("proof.md")])

    def prompted(self, by):
        run = self.to_build(PLAIN)
        run.sent_back_by, run.heed_note = by, True
        prompts = Path(cli.__file__).parent / "prompts"
        methods = ["Do it.", *((prompts / name).read_text(encoding="utf-8") for name in ("revise.md", "rethink.md", "reply-replan.md"))]
        return "\n".join(engine_base.step_prompt(run, {"id": "build", "kind": "agent"}, method, {}) for method in methods)

    def caused(self, by):
        run = self.to_build(PLAIN)
        run.sent_back_by = by
        self.engine.save(run)
        (self.kept() / "feedback.md").write_text(SAID, encoding="utf-8")
        self.tools.replies = ["tests"]
        cli.suggest_cause(self.engine, self.root, self.load())
        return self.tools.asked[-1]["prompt"]

    def cleaned(self, by):
        run = self.to_build(PLAIN)
        self.tools.denied_text = {"a": "git status && git push --force"}
        return self.engine._cleaner(run)(said.marked(DENIED, by), True)

    def noted(self, by):
        run = self.to_build(PLAIN)
        run.guidance = [{"text": SAID, "read": False, "planned": False, "by": by}]
        return note.prompt_added(self.engine, run, run.current)

    def pointed(self, by):
        run = self.to_build(PLAIN)
        run.sent_back_by, run.heed_note = "person", True
        (self.kept() / "feedback.md").write_text(said.marked(SAID, by), encoding="utf-8")
        return engine_base.step_prompt(run, {"id": "build", "kind": "agent"}, "Do it.", {"{run}": str(self.kept())})

    def boarded(self, by):
        self.to_build(PLAIN)
        path = self.kept() / "answers.md"
        path.write_text(said.marked(SAID, by), encoding="utf-8")
        return "".join(span.text for span in boardview.file_row([], str(path), 40).spans)


class Words(Sent):
    def test_an_event_with_words_has_a_sender(self):
        for kind, event in events.table().items():
            if events.NOTE in (event.required | event.optional).values():
                with self.subTest(kind):
                    self.assertIn("by", event.optional)

    def swept(self):
        """What a learn sweep gives its agent: the index, and the copy of `feedback.md`."""
        self.tools.denied_text = {"a": "git status && git push --force"}
        sweep = a_run(self.engine.store, self.root, "sweep-learn-2", repo="repo", sweeping="learn")
        learn.gather(self.engine.store, sweep, time.time() + 1, self.engine._cleaner, self.engine.tools.escape)
        files = self.engine.store.files(sweep)
        return (files / "rounds.md").read_text(encoding="utf-8"), "".join(path.read_text(encoding="utf-8") for path in files.rglob("feedback.md"))

    def test_a_sweep_cuts_a_denied_command_from_words_no_person_is_saved_for(self):
        for by in SENDERS:
            with self.subTest(by=by):
                self.setUp()
                self.command("override", DENIED, "principal" if by == "principal" else "terminal")
                if not by:
                    log = self.engine.store.root / "events.jsonl"
                    log.write_text(log.read_text(encoding="utf-8").replace('"by": "person"', '"by": ""'), encoding="utf-8")
                self.assertEqual("git push --force" in self.swept()[0], by == "person")

    def test_a_sweep_cuts_a_denied_command_from_notes_of_the_principal_and_none_of_a_person_before_them(self):
        self.command("send-to", f"Mine. {DENIED}", "terminal")
        self.build(self.load())
        self.park()
        self.send("send-to", "DE-1", "build", f"Its own. {DENIED}")
        _, notes = self.swept()
        self.assertIn(f"Mine. {DENIED}", notes)
        self.assertIn("Its own. Run <denied command> first", notes)

    def test_the_work_item_says_the_principal_sent_the_words(self):
        for command in ("override", "send-to", "rethink"):
            for by in ("principal", "terminal"):
                with self.subTest(command, by=by):
                    self.setUp()
                    self.command(command, SAID, by)
                    [posted] = [one for one in self.source.reports if SAID in one]
                    self.assertEqual(FROM_PRINCIPAL in posted, by == "principal")


if __name__ == "__main__":
    unittest.main()
