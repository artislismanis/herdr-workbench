"""Each place that writes or reads the words of an answer, a retry, a pass, a send-back or a rejection knows who sent them: said.py."""

import isolation  # noqa: F401
import ast
import json
import sys
import time
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "tests"))
sys.path.insert(0, str(PLUGIN))

from test_learn import a_run  # noqa: E402
from test_principal_words import FROM_PRINCIPAL, SAID, Sent  # noqa: E402
from workshop import answers, boardview, causes, events, lead, learn  # noqa: E402
from workshop.features import catch_up  # noqa: E402
from workshop.pipeline import load  # noqa: E402

FILES = ("answers.md", "feedback.md", "answers.jsonl")
KINDS = {"retried", "overridden", "rejected"}  # the events with words that a reader looks for by type

# Each place, with the name it takes the sender from. A new place goes here, and takes it from said.py.
KNOWS = {
    # These write the words.
    "engine_interventions.py:_intervened": "_by",
    "engine_interventions.py:_keep_guidance": "_said",
    "engine_interventions.py:retry": "_by",
    "engine_interventions.py:_pass_step": "_by",
    "engine_interventions.py:_carry_on": "_by",
    "engine_interventions.py:reject": "_by",
    "engine_interventions.py:_send_back": "_by",
    "engine_interventions.py:answer": "_by",
    "engine_planning.py:_answer": "_said",
    "features/note.py:note": "by",
    # These read them.
    "answers.py:of_person": "said_by",
    "answers.py:listing": "said_by",
    "lead.py:consult_proposals": "of_person",
    "lead.py:settle_proposals": "of_person",
    "lead.py:cards": "of_person",
    "features/plan_clash.py:decided": "of_person",
    "features/plan_clash.py:by_person": "said_by",
    "learn.py:_rounds": "said_by",
    "engine_steps.py:_cleaner": "FROM_PRINCIPAL",
    "features/catch_up.py:retries_and_answers": "said_by",
    "features/own_rework.py:_plan_stops": "said_by",
    "features/note.py:_worded": "said_by",
    "engine_proof.py:_hidden_failures": "said_by",
    "engine_base.py:step_prompt": "holds_principal_words",
    "engine_base.py:holds_principal_words": "in_files",
    "boardview.py:file_row": "in_files",
    "causes.py:prompt": "said_by",
    "__main__.py:suggest_cause": "PRINCIPAL",
}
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


def names(node):
    return {one.id if isinstance(one, ast.Name) else one.attr if isinstance(one, ast.Attribute) else one.arg for one in ast.walk(node) if isinstance(one, (ast.Name, ast.Attribute, ast.keyword, ast.arg))}


def holds_words(node):
    """Whether it touches a file, a log, a field or an event that holds the words."""
    text = {one.value for one in ast.walk(node) if isinstance(one, ast.Constant) and isinstance(one.value, str)}
    calls = [one for one in ast.walk(node) if isinstance(one, ast.Call) and isinstance(one.func, ast.Attribute)]
    return (
        any(file in one for file in FILES for one in text)
        or "feedback" in text
        or bool({"guidance", "passed_lines", "principal_sent"} & {one.attr for one in ast.walk(node) if isinstance(one, ast.Attribute)})
        or any(ast.unparse(one.func) in ("answers.entries", "answers.record", "answers.listing", "answers.of_person") for one in calls)
        or any(one.func.attr == "event" and any(word.arg == "note" for word in one.keywords) for one in calls)
        or bool(KINDS & text and "type" in text)
    )


class EachPlace(unittest.TestCase):
    def test_each_place_that_holds_the_words_knows_who_sent_them(self):
        found, uses = set(), {}
        for place, node in places():
            uses[place] = uses.get(place, set()) | names(node)
            if holds_words(node):
                found.add(place)
        new = sorted(found - KNOWS.keys() - NEEDS_NONE.keys())
        self.assertEqual(new, [], "these hold saved words. Take the sender from said.py, then add each to KNOWS")
        self.assertEqual([place for place in (*KNOWS, *NEEDS_NONE) if place not in uses], [], "these have gone")
        for place, sender in KNOWS.items():
            with self.subTest(place):
                self.assertIn(sender, uses[place], "it says nothing of who sent the words")
        for kind, event in events.table().items():
            if events.NOTE in (event.required | event.optional).values():
                with self.subTest(event=kind):
                    self.assertIn("by", event.optional, "an event with words has no sender")
        for place, node in places():
            for call in (one for one in ast.walk(node) if isinstance(one, ast.Call) and isinstance(one.func, ast.Attribute) and one.func.attr == "event"):
                if "note" in (words := {word.arg for word in call.keywords}):
                    with self.subTest(place, line=call.lineno):
                        self.assertIn("by", words, "it logs words with no sender")


class Readers(Sent):
    """What each reader says of words of the Principal, of a person, and of an entry from before the sender was saved."""

    WHO = (("principal", "the Principal, an agent,"), ("terminal", "you"), ("old", "you"))
    DENIED = "Run git push --force first"

    def forget_senders(self):
        for name in ("events.jsonl", "answers.jsonl"):
            path = self.engine.store.root / name
            lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
            path.write_text("".join(json.dumps({key: value for key, value in line.items() if key != "by"}) + "\n" for line in lines), encoding="utf-8")

    def swept(self):
        """What a learn sweep gives its agent: the index, and the copy of `feedback.md`."""
        self.tools.denied_text = {"a": "git status && git push --force"}
        sweep = a_run(self.engine.store, self.root, "sweep-learn-2", repo="repo", sweeping="learn")
        learn.gather(self.engine.store, sweep, time.time() + 1, self.engine._cleaner, self.engine.tools.escape)
        files = self.engine.store.files(sweep)
        return (files / "rounds.md").read_text(encoding="utf-8"), "".join(path.read_text(encoding="utf-8") for path in files.rglob("feedback.md"))

    def test_a_sweep_says_who_passed_and_cuts_a_denied_command_from_words_of_the_principal(self):
        for by, who in self.WHO:
            with self.subTest(by=by):
                self.setUp()
                self.command("override", self.DENIED, "principal" if by == "principal" else "terminal")
                if by == "old":
                    self.forget_senders()
                index, _ = self.swept()
                self.assertIn(f"### {who} passed the stopped build step", index)
                self.assertEqual("git push --force" in index, by != "principal")

    def test_a_sweep_says_who_rejected(self):
        for by, who in self.WHO:
            with self.subTest(by=by):
                self.setUp()
                run = self.engine.start("repo", "DE-1", self.root, "main", load("gated"), self.source)
                run = self.finish_agent(run, run.step_agent or run.agent, "tasks", "VERDICT: READY\n")
                self.engine.principal = by == "principal"
                self.engine.reject(run, SAID)
                if by == "old":
                    self.forget_senders()
                self.assertIn(f"### {who} rejected it", self.swept()[0])

    def test_a_sweep_cuts_a_denied_command_from_notes_of_the_principal_and_none_of_a_person_before_them(self):
        self.command("send-to", f"Mine. {self.DENIED}", "terminal")
        self.build(self.load())
        self.park()
        self.send("send-to", "DE-1", "build", f"Its own. {self.DENIED}")
        _, notes = self.swept()
        self.assertIn(f"Mine. {self.DENIED}", notes)
        self.assertIn("Its own. Run <denied command> first", notes)

    def test_no_standing_decision_comes_from_words_of_the_principal(self):
        for command in ("answer", "retry", "override"):
            with self.subTest(command):
                self.setUp()
                self.command(command, SAID)
                self.assertEqual([(one["answer"], one["by"]) for one in answers.entries(self.engine.store)], [(SAID, "principal")])
                self.assertIn(f"{command} by the Principal, an agent\nQ:", answers.listing(self.engine.store))
                self.assertIsNone(lead.consult_proposals(self.engine, {}))
                self.assertEqual(self.tools.asked, [])
                self.park()
                self.send("retry", "DE-1", "Use the new one.", by="terminal")
                self.tools.replies = [json.dumps({"proposals": [{"line": "Use the old parser.", "why": "Said.", "answers": [1], "beyond": "Always."}]})]
                found = lead.consult_proposals(self.engine, {})
                self.assertIn("Use the new one.", self.tools.asked[-1]["prompt"])
                self.assertNotIn(SAID, self.tools.asked[-1]["prompt"])
                lead.settle_proposals(self.engine, found)
                self.assertEqual(lead.pending(self.engine), [])  # it cites the Principal's

    def test_an_answer_with_no_sender_still_counts_as_yours(self):
        self.command("answer", SAID, "terminal")
        self.forget_senders()
        self.assertIn(" answer\nQ:", answers.listing(self.engine.store))
        self.tools.replies = [json.dumps({"proposals": []})]
        lead.consult_proposals(self.engine, {})
        self.assertIn(SAID, self.tools.asked[-1]["prompt"])

    def test_catch_up_says_who_retried(self):
        for by, who in (("principal", "the Principal, an agent"), ("terminal", catch_up.BY_HAND), ("old", catch_up.BY_HAND)):
            with self.subTest(by=by):
                self.setUp()
                self.command("retry", SAID, "principal" if by == "principal" else "terminal")
                if by == "old":
                    self.forget_senders()
                retried, _ = catch_up.retries_and_answers(self.engine.store.history())
                self.assertEqual([(one["by"], one["why"]) for one in retried][-1], (who, SAID))

    def test_catch_up_says_who_answered(self):
        for by, who in (("principal", "the Principal, an agent"), ("terminal", "workshop"), ("old", "workshop")):
            with self.subTest(by=by):
                self.setUp()
                self.command("answer", SAID, "principal" if by == "principal" else "terminal")
                if by == "old":
                    self.forget_senders()
                _, answered = catch_up.retries_and_answers(self.engine.store.history())
                self.assertEqual([one["via"] for one in answered], [who])

    def test_the_work_item_says_the_principal_sent_the_words(self):
        for command in ("override", "send-to", "rethink"):
            for by in ("principal", "terminal"):
                with self.subTest(command, by=by):
                    self.setUp()
                    self.command(command, SAID, by)
                    [posted] = [one for one in self.source.reports if SAID in one]
                    self.assertEqual(FROM_PRINCIPAL in posted, by == "principal")

    def test_the_board_calls_a_file_yours_only_where_all_of_it_is(self):
        for by, label in (("terminal", "your answers"), ("principal", "answers, some not yours")):
            with self.subTest(by=by):
                self.setUp()
                self.command("answer", SAID, by)
                row = boardview.file_row([], str(self.kept() / "answers.md"), 40)
                self.assertIn(label, "".join(span.text for span in row.spans))

    def test_the_read_of_a_cause_says_who_sent_the_work_back(self):
        self.assertIn("Pick why a person sent this work back.", causes.prompt(SAID))
        self.assertIn("Pick why the Principal, an agent, sent this work back.", causes.prompt(SAID, "principal"))


if __name__ == "__main__":
    unittest.main()
