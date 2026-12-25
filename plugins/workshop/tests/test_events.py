import isolation  # noqa: F401
import ast
import json
import subprocess
import sys
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))

from workshop import cost, events, features, transcripts  # noqa: E402
from workshop.boardview import WORK  # noqa: E402
from workshop.chat import Chat  # noqa: E402
from workshop.features import verdict, week_figures  # noqa: E402
from workshop.store import Run, Store  # noqa: E402
from workshop.tools import Tools  # noqa: E402


def sources():
    """The plugin's code, and each folder feature files come from."""
    return sorted({*(PLUGIN / "workshop").rglob("*.py"), *(path for folder in features.__path__ for path in Path(folder).glob("*.py"))})


def calls():
    """Every place the code logs an event: where, its type if that's written out, the fields written out, and whether more come through **."""
    for path in sources():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        own = {id(n) for c in ast.walk(tree) if isinstance(c, ast.ClassDef) and c.name == "Store" for n in ast.walk(c)}
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute) or id(node) in own:
                continue
            on_store = ast.unparse(node.func.value).split(".")[-1] == "store"
            if node.func.attr == "event" or node.func.attr == "note" and on_store:
                at = 1 if node.func.attr == "event" else 2
                kind = node.args[at].value if len(node.args) > at and isinstance(node.args[at], ast.Constant) else None
                yield f"{path.name}:{node.lineno}", kind, [k.arg for k in node.keywords if k.arg], any(k.arg is None for k in node.keywords)


class Events(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Store(self.root / "state")
        self.run_ = Run("r", "1", "/r", "main", {"steps": []})
        self.log = self.store.root / "events.jsonl"

    def spent_by_a_step(self):
        folder = self.root / "transcripts"
        folder.mkdir()
        turn = {"type": "assistant", "timestamp": "2026-10-31T09:00:00+00:00", "message": {"id": "m", "model": "claude-sonnet-5-5", "usage": {"input_tokens": 1}}}
        (folder / "s.jsonl").write_text(json.dumps(turn))
        with mock.patch.object(transcripts, "transcripts", return_value=folder):
            return cost.spent(Path("/w"), 0, 2e10)

    def spent_by_one_call(self):
        done = subprocess.CompletedProcess([], 0, json.dumps({"result": "[]", "usage": {}}), "")
        with mock.patch("workshop.tools.subprocess.run", return_value=done):
            Chat({}, self.store, Tools().claude)._ask("chat-find", "hi", ["Read"])
        return self.store.history()[-1]

    def test_every_event_the_code_logs_is_in_the_table_with_its_fields(self):
        logged, spread = defaultdict(set), set()
        ending = {kind for kind, event in events.EVENTS.items() if event.optional.get("outcome") is events.ENDED["outcome"]}
        for where, kind, given, more in calls():
            with self.subTest(where):
                self.assertIsInstance(kind, str, "write the type out, so it can be checked")
                self.assertIn(kind, events.table())
                if more:
                    spread.add(kind)
                else:
                    self.store.note("r", "1", kind, **dict.fromkeys(given))
                logged[kind] |= set(given)
        self.assertEqual(spread, {"spent", "finding", "step", "trial_verdict", "week_figure", *ending}, "log what a new ** passes here too")
        for kind in ending:
            logged[kind].add("outcome")  # spread in by `Run.conclude`, only where the event ended the run
        logged["finding"].add("reason")  # spread in only where something was said
        logged["finding"].add("cause")  # spread in only on a blocking finding
        logged["step"].add("peak_context")  # spread in only where a round recorded one
        logged["step"].add("together")  # spread in only for the two reviews
        logged["step"].add("conflict")  # the store adds this, for an agent on a conflict
        logged["step"] |= {"arm", "model", "share", "effort", "trial", "decides", "guards", "later"}  # the store adds these, and `step` below, for a step on trial
        logged["trial_verdict"] |= verdict.logged(verdict._judged(verdict.Trial("qa", "a1"))).keys()
        logged["week_figure"] |= week_figures.rows([], 0, WORK)[0].keys()
        logged["parked"].add("step")
        logged["waiting"].add("step")
        logged["sent_back"] = {"step", "by", "verdict"}  # on older lines only, before `sent_to`
        self.store.event(self.run_, "spent", step="plan", asked=False, **self.spent_by_a_step())
        for line in (self.store.history()[-1], self.spent_by_one_call()):
            logged["spent"] |= line.keys() - events.COMMON.keys()
        self.assertEqual(set(logged), set(events.table()), "the table lists an event nothing logs")
        for kind, event in events.table().items():
            with self.subTest(kind):
                self.assertEqual(logged[kind], {*event.required, *event.optional})

    def test_an_unknown_type_is_refused_and_nothing_is_written(self):
        with self.assertRaisesRegex(events.Refused, "'landd' isn't an event"):
            self.store.event(self.run_, "landd", state="merged")
        self.assertFalse(self.log.exists())

    def test_a_missing_field_is_refused_and_nothing_is_written(self):
        self.store.event(self.run_, "approved")
        before = self.log.read_text()
        with self.assertRaisesRegex(events.Refused, "a sent_back event needs by, verdict"):
            self.store.note("r", "1", "sent_back", step="qa")
        self.assertEqual(self.log.read_text(), before)

    def test_an_empty_value_counts_as_there(self):
        self.store.event(self.run_, "held", reason="")
        self.assertEqual(self.store.history()[-1]["reason"], "")

    def test_older_lines_read_back_as_they_are(self):
        old = [{"type": "skipped", "repo": "r", "key": "1", "proposals": [1]}, {"type": "gone", "repo": "r", "key": "1"}, {"type": "spent", "repo": "r", "key": "1", "step": "plan"}]
        self.log.write_text("".join(json.dumps(line) + "\n" for line in old))
        self.assertEqual(self.store.events(self.run_), old)


if __name__ == "__main__":
    unittest.main()
