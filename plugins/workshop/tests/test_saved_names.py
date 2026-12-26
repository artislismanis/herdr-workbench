"""The table between the names in the code and those in the saved files: docs/reference/run-files.md, The names in the saved files."""

import isolation  # noqa: F401
import contextlib
import io
import json
import os
import random
import runpy
import sys
import tempfile
import unittest
from dataclasses import asdict, fields
from fnmatch import fnmatchcase
from itertools import combinations
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parents[1] / "evals"), str(Path(__file__).resolve().parent)]

import escaped  # noqa: E402
from board_fakes import event, run as made  # noqa: E402
from test_trial import reviewed  # noqa: E402
from workshop import doctor, followups, reconcile, saved_names, store as store_module  # noqa: E402
from workshop.features import audit, catch_up, focus, otel  # noqa: E402
from workshop.merging import LANDED  # noqa: E402
from workshop.saved_names import EVENTS, RUNS, Row  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.store import FORMAT, Log, Run, Store, read_jsonl, read_state, run_from  # noqa: E402

RECORD = "workstreams/r--1/record.json"
SAMPLE = (
    Row(RUNS, "told", "seen"),  # the two swap, so a second pass would undo the first
    Row(RUNS, "seen", "told"),
    Row(EVENTS, "type=began", "claimed"),
    Row(EVENTS, "type=ran", "step"),
    Row(EVENTS, "type=undone", "reverted"),
    Row(EVENTS, "type=said_yes", "approved"),
    Row(EVENTS, "phase", "state"),
    Row(EVENTS, "phase=over", "done"),
    Row("workstreams/*/record.json", "tickets", "work_items"),
    Row("workstreams/*/record.json", "tickets.*.ticket", "work_item"),
    Row(followups.STATE, "notes", "drafts"),
    Row(reconcile.STATE, "asks", "cards"),
    Row(LANDED, "*.sha", "head"),
)
MERGED = (Row(EVENTS, "type=parked", "stopped"), Row(EVENTS, "type=waiting", "stopped", read_only=True))


def rows(*table):
    return mock.patch.object(saved_names, "ROWS", table)


def faults(table):
    """What would lose or mix up a name."""
    places, found = [], []
    for row in table:
        place, sign, name = row.saved.partition("=") if "=" in row.saved else row.saved.rpartition(".")
        places.append((place + sign, name, row))
    for (place, saved, one), (other_place, other_saved, other) in combinations(places, 2):
        if place != other_place or not (fnmatchcase(one.file, other.file) or fnmatchcase(other.file, one.file)):
            continue
        if saved == other_saved:
            found.append(f"{one.saved} has two rows")
        elif one.code == other.code and not (one.read_only or other.read_only):
            found.append(f"{one.saved} and {other.saved} are both written for {one.code}")
    for place, _, row in places:
        if row.read_only and not any((place, row.file, row.code) == (p, r.file, r.code) and not r.read_only for p, _, r in places):
            found.append(f"no old name is written for {row.code}")
    return found


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name) / "workshop")
        self.root = self.store.root
        self.log = self.root / EVENTS
        self.engine = SimpleNamespace(store=self.store)
        (self.root / RECORD).parent.mkdir(parents=True)

    def lines(self, *found):
        self.log.write_text("".join(f"{line if isinstance(line, str) else json.dumps(line)}\n" for line in found), encoding="utf-8")

    def saved(self, name):
        return json.loads((self.root / name).read_text(encoding="utf-8"))


class Shipped(Case):
    def test_the_shipped_rows_lose_no_name(self):
        self.assertEqual(faults(saved_names.ROWS), [])
        self.assertEqual(faults(SAMPLE + MERGED), [])

    def test_a_script_reads_the_table_without_the_package(self):
        self.assertEqual(runpy.run_path(saved_names.__file__)["EVENTS"], EVENTS)  # a relative import would fail here

    def test_a_bad_row_is_told(self):
        for why, *bad in (
            ("are both written", Row(EVENTS, "a", "c"), Row(EVENTS, "b", "c")),
            ("are both written", Row("workstreams/*/record.json", "t.*.a", "c"), Row(RECORD, "t.*.b", "c")),
            ("has two rows", Row(EVENTS, "type=a", "b"), Row(EVENTS, "type=a", "c")),
            ("no old name is written", Row(EVENTS, "type=a", "c", read_only=True), Row(EVENTS, "type=b", "c", read_only=True)),
        ):
            with self.subTest(bad=bad):
                self.assertIn(why, "".join(faults(bad)))

    def test_fixed_bytes_from_before_the_table_stay(self):
        fixed = (Path(__file__).parent / "saved_run.json").read_text(encoding="utf-8").strip().replace("@ROOT@", str(self.root))
        path = self.store.path("r", "7")
        path.write_text(json.dumps(json.loads(fixed), indent=2), encoding="utf-8")
        self.store.save(self.store.load("r", "7"))
        known = json.loads(fixed)
        kept = {name: value for name, value in json.loads(path.read_text(encoding="utf-8")).items() if name in known}  # a field added since has no bytes to match
        self.assertEqual(json.dumps(kept), fixed)
        state = b'{\n  "tickets": [\n    {\n      "ticket": "r/1",\n      "after": "\\u00e9"\n    }\n  ],\n  "log": []\n}'
        (self.root / RECORD).write_bytes(state)
        self.store.write(RECORD, self.store.read(RECORD))
        self.assertEqual((self.root / RECORD).read_bytes(), state)
        with mock.patch.object(store_module, "now", return_value="2026-12-25T10:00:00Z"):
            self.store.note("r", "1", "check_failed", reason="é")
        line = b'{"at": "2026-12-25T10:00:00Z", "type": "check_failed", "repo": "r", "key": "1", "reason": "\\u00e9"}\n'
        self.assertEqual(self.log.read_bytes(), line)
        with rows():
            self.assertEqual((json.dumps(saved_names.writer(EVENTS)(self.store.history()[0])) + "\n").encode(), line)


def anything(rng, depth=3):
    """JSON whose keys and values often hold a name of the sample."""
    words = ["tickets", "ticket", "notes", "phase", "over", "ran", "began", "é", "", "told"]
    kind = rng.randrange(6 if depth else 4)
    if kind == 4:
        return [anything(rng, depth - 1) for _ in range(rng.randrange(4))]
    if kind == 5:
        return {word: anything(rng, depth - 1) for word in rng.sample(words, rng.randrange(5))}
    return [rng.choice(words), rng.randrange(-5, 5), rng.random(), rng.choice((None, True))][kind]


def a_run(rng):
    run = made(str(rng.randrange(9)), stands=rng.choice(("working", "stop", "finished")))
    for name in ("told", "seen", "branch", "note", "last"):
        setattr(run, name, anything(rng) if name in ("note", "last") else rng.choice(("", "told", "x")))
    return run


class Always(Case):
    """Each rule on inputs made from a fixed seed."""

    def test_with_no_rows_old_and_new_code_agree(self):
        rng = random.Random(1295)

        def old_run_from(text):  # the code from before the table, as are the dumps below
            known = {f.name for f in fields(Run)}
            return Run(**{name: value for name, value in json.loads(text).items() if name in known})

        with rows():
            for _ in range(200):
                run, state = a_run(rng), {"x": anything(rng), "tickets": anything(rng)}
                self.store.save(run)
                text = self.store.path("r", run.key).read_text(encoding="utf-8")
                self.assertEqual(text, json.dumps({"format": FORMAT} | asdict(run), indent=2))
                self.assertEqual(run_from(text, Path("x")), old_run_from(text))
                self.store.write(RECORD, state)
                self.assertEqual((self.root / RECORD).read_text(encoding="utf-8"), json.dumps(state, indent=2))
                self.assertEqual(self.store.read(RECORD), state)
                self.lines(state, "[1]", "cut {", json.dumps(anything(rng)))
                old = [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines() if line != "cut {"]
                self.assertEqual(read_jsonl(self.log), old)
                self.assertEqual(Log(self.log).read(), [line for line in old if line is not None])
                self.assertIs(saved_names.reader(EVENTS)(state), state)

    def test_your_reviewed_comes_back_as_saved_under_its_old_name(self):
        rng = random.Random(1301)
        for _ in range(200):
            run = a_run(rng)
            run.your_reviewed = rng.choice((True, False))
            self.store.save(run)
            path = self.store.path("r", run.key)
            saved, before = json.loads(path.read_text(encoding="utf-8")), path.read_bytes()
            self.assertEqual((saved["self_reviewed"], "your_reviewed" in saved), (run.your_reviewed, False))
            self.assertIs(self.store.load("r", run.key).your_reviewed, run.your_reviewed)
            self.store.save(self.store.load("r", run.key))
            self.assertEqual(path.read_bytes(), before)

    def test_a_read_and_a_write_give_the_same_bytes(self):
        rng = random.Random(1295)
        with rows(*SAMPLE):
            for _ in range(200):
                run = a_run(rng)
                self.store.save(run)
                path = self.store.path("r", run.key)
                before = path.read_bytes()
                self.assertEqual(self.store.load("r", run.key), run)
                self.store.save(self.store.load("r", run.key))
                self.assertEqual(path.read_bytes(), before)
                items = [{"after": anything(rng), "ticket": anything(rng)} for _ in range(rng.randrange(4))]
                state = {"log": anything(rng), "tickets": rng.choice((items, anything(rng))), "é": anything(rng)}
                text = json.dumps(state, indent=2)
                (self.root / RECORD).write_text(text, encoding="utf-8")
                self.store.write(RECORD, self.store.read(RECORD))
                self.assertEqual((self.root / RECORD).read_text(encoding="utf-8"), text)
                line = {"at": "", "type": rng.choice(("began", "ran", "undone", "other")), "phase": rng.choice(("over", "running", 1, None)), "text": anything(rng)}
                read = saved_names.reader(EVENTS)(line)
                self.assertEqual(json.dumps(saved_names.writer(EVENTS)(read)), json.dumps(line))
                self.assertEqual(json.dumps(read["text"]), json.dumps(line["text"]))  # the same words elsewhere stay


class Mapped(Case):
    def setUp(self):
        super().setUp()
        patch = rows(*SAMPLE)
        patch.start()
        self.addCleanup(patch.stop)

    def test_a_run_and_each_state_file_have_the_code_names_in_and_the_saved_names_out(self):
        self.store.save(made(told="t", seen="s"))
        run = self.saved("runs/r--1.json")
        self.assertEqual((run["seen"], run["told"]), ("t", "s"))
        self.assertEqual((self.store.load("r", "1").told, self.store.all()[0].seen), ("t", "s"))
        for name, code, saved, read in (
            (RECORD, {"work_items": [{"work_item": "tickets"}]}, {"tickets": [{"ticket": "tickets"}]}, lambda: read_state(self.store, RECORD)),
            (followups.STATE, {"drafts": ["notes"]}, {"notes": ["notes"]}, lambda: followups.read_state(self.engine)),
            (reconcile.STATE, {"cards": []}, {"asks": []}, lambda: reconcile.read_state(self.engine)),
            (LANDED, {"u": {"head": "1"}, "v": "head"}, {"u": {"sha": "1"}, "v": "head"}, lambda: focus.loaded(self.root / LANDED)),
        ):
            with self.subTest(name=name):
                self.store.write(name, code)
                self.assertEqual(self.saved(name), saved)
                self.assertEqual(read(), code)
                self.assertEqual(self.store.read(name), code)

    def test_each_reader_of_the_log_gives_the_code_names(self):
        done = event("ran", step="ai-review", phase="over", arm="main")
        self.lines(event("began"), done, event("began"), done, event("undone", pr="https://github.com/o/r/pull/9", commit="abc"))
        types = ["claimed", "step", "claimed", "step", "reverted"]
        look = focus.Look(SimpleNamespace(store=self.store, clock=lambda: 0.0), {}, None)
        found = {
            "history": self.store.history(),
            "events": self.store.events(made()),
            "Log": Log(self.log).read(),
            "by_run": (log := Log(self.log)).read() and log.by_run["r", "1"],
            "catch_up": catch_up.logged(self.engine),
            "focus": look.events,
        }
        for name, events in found.items():
            with self.subTest(reader=name):
                self.assertEqual([e["type"] for e in events], types)
                self.assertEqual((events[1]["state"], "phase" in events[1]), ("done", False))
        size = self.log.stat().st_size
        at, records, last = otel._batch(self.log, 0, size, 10)
        self.assertEqual((at, [r["body"]["stringValue"] for r in records], last["type"]), (size, types, "reverted"))
        used = [reviewed(trial={"model": "sonnet", "share": 30, "runs": 1})]
        self.assertEqual([r.name for r in doctor.trials(used, self.log)], ["trial ai-review"])
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(self.root.parent)}), contextlib.redirect_stdout(io.StringIO()) as said:
            self.assertEqual(escaped.main([]), 0)
        self.assertIn("reverted by abc", said.getvalue())

    def test_another_log_has_no_part_in_the_rows_of_events(self):
        path = self.root / "answers.jsonl"
        path.write_text('{"type": "ran", "phase": "over"}\n', encoding="utf-8")
        self.assertEqual(read_jsonl(path), [{"type": "ran", "phase": "over"}])

    def test_the_version_before_the_rows_reads_what_this_one_writes(self):
        self.store.save(made(told="t", seen="s"))
        self.store.write(RECORD, {"work_items": [{"work_item": "r/1"}]})
        self.store.event(made(), "step", step="plan", state="done", verdict="PASSED")
        with rows():
            old = self.store.load("r", "1")
            self.assertEqual((old.seen, old.told), ("t", "s"))
            self.assertEqual(self.store.read(RECORD), {"tickets": [{"ticket": "r/1"}]})
            line, = self.store.history()
            self.assertEqual((line["type"], line["phase"], line["step"]), ("ran", "over", "plan"))
            old.seen = "changed by the old one"
            self.store.save(old)
        new = self.store.load("r", "1")
        self.assertEqual((new.told, new.seen), ("changed by the old one", "s"))

    def test_the_decision_log_keeps_the_saved_names_and_stays_whole(self):
        self.store.decided("", "r", "1", "approved", step="plan", by="you")
        self.store.event(made(), "step", step="plan", state="done", verdict="PASSED")
        self.store.decided("", "r", "1", "approved", step="plan", by="you")
        kinds = [json.loads(line)["type"] for line in (self.root / audit.LOG).read_text(encoding="utf-8").splitlines()]
        self.assertEqual(kinds, ["said_yes", "ran", "said_yes"])
        with contextlib.redirect_stdout(io.StringIO()) as said:
            self.assertEqual(audit.command(self.engine, {}, ["audit", "verify"], None), 0)
        self.assertIn("Entries: 3.", said.getvalue())

    def test_old_values_that_became_one_read_alike_and_an_old_one_is_written(self):
        with rows(*MERGED):
            self.lines(event("parked"), event("waiting"))
            self.assertEqual([e["type"] for e in self.store.history()], ["stopped", "stopped"])
            self.assertEqual(saved_names.writer(EVENTS)({"type": "stopped"}), {"type": "parked"})

    def test_the_saved_name_wins_where_both_are_there(self):
        for order in ({"phase": "over", "state": "x"}, {"state": "x", "phase": "over"}):
            self.assertEqual(saved_names.reader(EVENTS)(order), {"state": "done"})
        with rows(Row(EVENTS, "a", "c"), Row(EVENTS, "b", "c", read_only=True)):
            for order in ("abc", "cba", "bca"):
                self.assertEqual(saved_names.reader(EVENTS)({key: key for key in order}), {"c": "a"})
            self.assertEqual(saved_names.reader(EVENTS)({"b": 1, "c": 2}), {"c": 1})

    def test_unknown_names_are_treated_as_with_no_rows(self):
        self.store.save(made(told="t"))
        path = self.store.path("r", "1")
        path.write_text(json.dumps(self.saved("runs/r--1.json") | {"gone": 1}), encoding="utf-8")
        self.assertEqual(self.store.load("r", "1").told, "t")
        self.lines({"type": "new", "more": 1, "phase": "odd"})
        self.assertEqual(self.store.history(), [{"type": "new", "more": 1, "state": "odd"}])
        self.store.write(RECORD, {"more": "tickets"})
        self.assertEqual(self.store.read(RECORD), {"more": "tickets"})

    def test_a_file_of_the_wrong_shape_fails_as_with_no_rows(self):
        said = []
        for table in ((), SAMPLE):
            with rows(*table), contextlib.redirect_stderr(io.StringIO()) as err:
                with self.assertRaises(AttributeError):
                    run_from("[]", Path("x"))
                for text in ('[{"sha": 1}]', "3", "{"):
                    (self.root / LANDED).write_text(text, encoding="utf-8")
                    self.assertEqual(read_state(self.store, LANDED), {})
                    with self.assertRaises(ToolError):
                        focus.loaded(self.root / LANDED)
                self.lines("3", '["ran", {"phase": "over"}]')
                self.assertEqual(read_jsonl(self.log), [3, ["ran", {"phase": "over"}]])
                self.assertEqual(Log(self.log).read(), [3, ["ran", {"phase": "over"}]])
            said.append(err.getvalue())
        self.assertEqual(said[0], said[1])
        self.assertEqual(len(said[0].splitlines()), 3)

    def test_the_log_waits_for_a_cut_line_and_skips_a_broken_one(self):
        log = Log(self.log)
        self.lines(event("began"), "not json")
        with self.log.open("a", encoding="utf-8") as out:
            out.write('{"type": "ran", "pha')
        self.assertEqual([e["type"] for e in log.read()], ["claimed"])
        with self.log.open("a", encoding="utf-8") as out:
            out.write('se": "over"}\n')
        self.assertEqual(log.read()[1:], [{"type": "step", "state": "done"}])


if __name__ == "__main__":
    unittest.main()
