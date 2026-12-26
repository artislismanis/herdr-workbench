"""The move to format 3, from format 1 and from format 2: docs/reference/run-files.md, Moving saved runs to the new names."""

import isolation  # noqa: F401
import contextlib
import io
import json
import os
import random
import re
import shutil
import subprocess
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import test_move_state as base
import test_move_state_undo as undone
import test_otel
from workshop import doctor, pipeline, saved_names
from workshop.features import otel
from workshop.saved_names import EVENTS, RUNS, Row
from workshop.store import Log, Store

move_state, event = base.move_state, base.event
LOCKS, SHIPPED, GIT = move_state.locks, saved_names.ROWS, shutil.which("git")
LOG, OTEL, MOVED, LIST, TICKET, RECORD = "events.jsonl", "otel.json", "moved.json", "list.json", "runs/shop--K-1/ticket.json", "workstreams/a/record.json"
SAMPLE = (
    Row(RUNS, "told", "seen"),
    Row(RUNS, "ticket", "never"),  # `runs/*.json` fits a file in the folder of a run too, by a plain match
    Row("runs/*/ticket.json", "ticket", "work_item"),
    Row(EVENTS, "type=rejected", "sent_to"),
    Row(EVENTS, "type=ran", "step"),
    Row(EVENTS, "type=went", "step", read_only=True),
    Row(EVENTS, "phase", "stage"),
    Row("sizes.json", "*.ticket", "work_item"),
    Row("follow-ups.json", "notes", "drafts"),
    Row("leftovers.json", "looked", "at"),
    Row("landed.json", "*.sha", "head"),
    Row("workstreams/*/record.json", "tickets", "work_items"),
    Row("workstreams/*/record.json", "tickets.*.ticket", "work_item"),
    Row("workstreams/reconcile.json", "asks", "cards"),
)
OLD = {"sizes.json": {"shop/K-1": {"ticket": "S", "say": "ticket"}}, "follow-ups.json": {"notes": ["notes"]}, "leftovers.json": {"looked": "looked"}, "landed.json": {"u": {"sha": "sha"}},
       RECORD: {"tickets": [{"ticket": "tickets"}], "log": [{"ticket": 1}]}, "workstreams/reconcile.json": {"asks": [{"asks": 1}]}, TICKET: {"ticket": {"ticket": "x"}, "told": 1}}
NEW = {"sizes.json": {"shop/K-1": {"work_item": "S", "say": "ticket"}}, "follow-ups.json": {"drafts": ["notes"]}, "leftovers.json": {"at": "looked"}, "landed.json": {"u": {"head": "sha"}},
       RECORD: {"work_items": [{"work_item": "tickets"}], "log": [{"ticket": 1}]}, "workstreams/reconcile.json": {"cards": [{"asks": 1}]},
       "runs/shop--K-1/work-item.json": {"work_item": {"ticket": "x"}, "told": 1}}
NO, SENT = event("rejected", note="No.", by="person"), event("sent_to", step="build", by="board", sender="qa", verdict="REJECTED", who="") | {"at": "2026-12-01T10:00:01Z"}


class Format3(undone.Undo):
    def setUp(self):
        super().setUp()
        for patch in (mock.patch.object(saved_names, "ROWS", SAMPLE), mock.patch.object(move_state, "shipped", lambda: vars(saved_names))):
            patch.start()
            self.addCleanup(patch.stop)

    def run_2(self, key="K-1", **more):
        self.write(f"runs/shop--{key}.json", {"format": 2, "repo": "shop", "key": key, "state": "working", "told": "told"} | more)

    def second(self, *log):
        """A state in format 2 with each file that moves."""
        self.run_2()
        for name, content in OLD.items():
            self.write(name, content)
        self.write("runs/shop--K-1/answers.md", f"See {self.at('ticket.json')}, ticket.json and {self.at('ticket.json.bak')}\n")
        self.write(LOG, list(log or [event("ran", phase="phase"), NO, SENT]))
        self.write("wait-lead.json", {"read": 3, "told": {}})

    def first_move(self):
        """Moves a state in format 1 to format 2, with the files that the script of the first move left."""
        names, backup, entries = move_state.Names(self.root, move_state.load(move_state.TABLES)), self.root / "before-move-20251225-030000", []
        for path in move_state.saved(self.root):
            name, old = str(path.relative_to(self.root)), path.read_bytes()
            if name.endswith(".md"):
                new = names.paths(old.decode()).encode()
            elif name == LOG:
                new = b"".join(json.dumps(names.event(json.loads(line))).encode() + b"\n" for line in old.splitlines())
            else:
                new = json.dumps(names.run(json.loads(old)), indent=2).encode()
            to = str(Path(name).with_name(names.file_name(path.name)))
            move_state.put(backup / name, old, path)
            entries.append({"old": name, "new": to, "old_sha256": move_state.digest(old), "new_sha256": move_state.digest(new), "new_size": len(new)})
            move_state.put(self.root / to, new, path)
            if to != name:
                path.unlink()
        self.write(f"{backup.name}/{LIST}", {"events_size": next((one["new_size"] for one in entries if one["old"] == LOG), 0), "files": entries, "kept": []})
        self.write(MOVED, {"at": "2025-12-25T03:00:00Z", "backup": backup.name})
        return backup

    def moved_log(self, *log):
        self.fresh()
        self.write(LOG, list(log))
        self.apply()
        return self.read(LOG)


class Moves(Format3):
    def test_each_start_reaches_format_3_in_one_run_and_a_second_apply_writes_nothing(self):
        def one():
            self.small()
            for name, content in OLD.items():
                self.write(name, content)

        def two():
            one()
            self.first_move()

        for start in (one, two, self.second):
            with self.subTest(start=start.__name__):
                self.fresh()
                start()
                self.apply()
                self.assertEqual((self.read("runs/shop--K-1.json")["format"], self.read(MOVED)["format"]), (3, 3))
                self.assertEqual({name: self.read(name) for name in NEW}, NEW)
                self.assertFalse((self.root / TICKET).exists())
                before = self.snap()
                self.assertRegex(self.apply(), r"^Moved at \d{4}-")
                self.assertEqual(self.snap(), before)

    def test_only_names_and_paths_to_a_renamed_file_change(self):
        self.second()
        self.apply()
        self.assertEqual(self.read("runs/shop--K-1.json"), {"format": 3, "repo": "shop", "key": "K-1", "state": "working", "seen": "told"})
        self.assertEqual((self.root / "runs/shop--K-1/answers.md").read_text(), f"See {self.at('work-item.json')}, ticket.json and {self.at('ticket.json.bak')}\n")
        self.assertEqual(self.read(LOG)[0], event("step", stage="phase"))

    def test_content_in_format_2_never_goes_through_the_first_step(self):
        kept = [event("intervened", what="override", step=""), event("spent", step="lead", usd=1), event("held", held_as="stop", reason="implement says")]
        for has_moved in (True, False):
            self.fresh()
            self.run_2()
            self.write("runs/shop--K-1/brief.md", "")
            self.write(LOG, kept)
            if has_moved:
                self.write(MOVED, {"at": "x", "backup": "gone"})
            self.apply()
            self.assertEqual(self.read(LOG), kept)
            self.assertTrue((self.root / "runs/shop--K-1/brief.md").exists())

    def test_a_log_with_no_run_has_format_1_only_where_a_line_says_so(self):
        override = event("intervened", what="override", step="")
        self.assertEqual([one.get("what") for one in self.moved_log(override)], ["override"])
        self.assertEqual([one.get("what") for one in self.moved_log(override, event("parked", reason="x"))], ["over-cap", None])

    def test_a_state_file_that_holds_a_list_moves_and_undoes(self):
        name = "runs/shop--K-1/old-faults.json"
        self.run_2()
        self.write(name, [{"ticket": "K-2"}])
        before = self.snap()
        with mock.patch.object(saved_names, "ROWS", SHIPPED):
            self.apply()
            self.assertEqual(self.read(name), [{"work_item": "K-2"}])
            self.undo()
        self.assertEqual(self.snap(), before)

    def lacks(self, row):
        """Whether the script leaves the name of this row in a file it fits."""
        self.fresh()
        path, is_value, value = row.saved.partition("=")
        *above, last = path.replace("*", "any").split(".")
        name = row.file.replace("*", "x")
        found = {last: value if is_value else "text"}
        for key in reversed(above):
            found = {key: found}
        self.write(name, [found] if name == LOG else ({"format": 2} if row.file == RUNS else {}) | found)
        self.apply()
        name = name if (self.root / name).exists() else name.replace("ticket.json", "work-item.json")
        found = self.read(name)[0] if name == LOG else self.read(name)
        words = re.findall(r'"([^"]*)"', json.dumps(found))
        return row.code not in words or (value or last) in words

    def test_the_script_applies_each_shipped_row_and_the_check_fails_for_a_file_it_doesnt_move(self):
        self.assertEqual([row for row in SAMPLE if self.lacks(row)], [])
        for row in SHIPPED:
            with mock.patch.object(saved_names, "ROWS", (row,)):
                self.assertFalse(self.lacks(row), row)
        with mock.patch.object(saved_names, "ROWS", (row := Row("top.json", "ticket", "work_item"),)):
            self.assertTrue(self.lacks(row))

    def test_the_rows_are_read_from_the_code_beside_the_script(self):
        mock.patch.stopall()
        found = base.script("move_state")
        self.assertEqual([tuple(row) for row in found.shipped()["ROWS"]], [tuple(row) for row in SHIPPED])
        found.CHECKOUT = self.temp
        with self.assertRaisesRegex(found.Fault, "saved_names.py: it isn't there"):
            found.shipped()


class Pairs(Format3):
    def test_a_pair_becomes_one_line_in_the_place_of_the_first(self):
        other = event("ready", key="K-2")
        whole = SENT | {"note": "No.", "who": "person"}
        self.assertEqual(self.moved_log(NO, other, SENT), [whole, other])
        self.assertEqual(self.moved_log(NO, SENT | {"who": "principal"}), [whole | {"who": "principal"}])
        old = event("sent_back", step="implement", by="qa", verdict="REJECTED")
        self.assertEqual(self.moved_log(NO, old), [event("sent_to", step="build", by="unknown", sender="qa", verdict="REJECTED", note="No.", who="person")])

    def test_a_line_with_no_pair_stays_and_changes_only_by_the_rows(self):
        for after in (SENT | {"verdict": "FAILED"}, SENT | {"key": "K-2"}, SENT | {"repo": "till"}, event("ready")):
            self.assertEqual(self.moved_log(NO, after), [NO | {"type": "sent_to"}, after])
        self.assertEqual(self.moved_log(NO, event("ready"), SENT), [NO | {"type": "sent_to"}, event("ready"), SENT])

    def test_the_count_rejected_stays_and_a_place_between_the_lines_goes_ahead_of_the_merged_line(self):
        other = event("ready", key="K-2")
        for log, place, want in (([other, NO, SENT, other], 2, 1), ([other, NO, SENT, other], 3, 2), ([NO, other, SENT], 1, 0), ([NO, other, SENT], 2, 1)):
            self.fresh()
            self.write(LOG, log)
            self.sends(place, place, place, rejected=4)
            before = self.snap()
            self.apply()
            found = self.read(OTEL)
            ends = move_state.line_ends((self.root / LOG).read_bytes())
            self.assertEqual((ends.index(found["live"]), found["rejected"]), (want, 4), (log, place))
            self.undo()
            self.assertEqual(self.snap(), before)

    def test_no_event_goes_out_twice_and_none_is_left_out(self):
        server = test_otel.serve(self)
        settings = {"CLAUDE_CODE_ENABLE_TELEMETRY": "1", "OTEL_LOGS_EXPORTER": "otlp", "OTEL_EXPORTER_OTLP_ENDPOINT": f"http://127.0.0.1:{server.server_port}"}
        (self.temp / "settings.json").write_text(json.dumps({"env": settings}))
        patch = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.temp)})
        patch.start()
        self.addCleanup(patch.stop)

        def send(past=False):
            with contextlib.redirect_stdout(io.StringIO()), mock.patch.object(saved_names, "ROWS", SHIPPED):
                otel.consult(SimpleNamespace(store=Store(self.root)), {})
                if past:
                    otel.send_past(SimpleNamespace(store=Store(self.root)), {}, ["send-past"], None)

        line = lambda n: json.dumps(event("ready", key=f"N-{n}")).encode() + b"\n"
        pair = lambda n: b"".join(json.dumps(one | {"key": f"N-{n}"}).encode() + b"\n" for one in (NO, SENT))
        self.add(line(0) + pair(1))
        send()
        self.add(pair(2) + line(3))
        send()
        self.add(pair(4))
        self.apply()
        self.add(line(5))
        send(True)
        self.undo()
        self.add(line(6))
        send(True)
        send(True)
        sent = [value for _, _, body, _ in server.got for one in test_otel.records(body) for value in test_otel.attributes(one).values() if str(value).startswith("N-")]
        self.assertEqual({f"N-{n}": sent.count(f"N-{n}") for n in range(7)}, {"N-0": 1, "N-1": 1, "N-2": 2, "N-3": 1, "N-4": 1, "N-5": 1, "N-6": 1})  # the two of N-2 went out before they were merged


class Waits(Format3):
    """The count of events in each `wait-*.json`, which a merged pair makes too high."""

    def test_a_wait_with_no_count_is_named_and_left(self):
        for text in ("{", "[]", "{}", '{"read": true}', '{"read": -1}'):
            self.fresh()
            self.second()
            self.write("wait-lead.json", text)
            before = self.snap()
            self.assertIn("Left as it is: wait-lead.json: it has no count of the events read", self.apply())
            self.assertEqual((self.root / "wait-lead.json").read_text(), text)
            self.undo()
            self.assertEqual(self.snap(), before)

    def test_an_undo_cut_off_at_any_write_corrects_a_count_used_since_once(self):
        def start():
            self.fresh()
            self.second(event("ran"), NO, SENT, event("ran"), event("ran"))
            self.apply()
            self.write("wait-lead.json", {"read": 3, "told": {"x": 1}})  # the first `ran` after the pair
            return str(self.last())

        for stop in range(len(self.cut(None, "--undo", start(), "--apply"))):
            backup = start()
            self.assertIsNone(self.cut(stop, "--undo", backup, "--apply"))
            self.undo(backup)
            self.assertEqual(self.read("wait-lead.json"), {"read": 4, "told": {"x": 1}}, stop)
            self.assertEqual({json.loads(path.read_text())["read"] for path in self.root.glob("after-move-*/wait-lead.json*")}, {3}, stop)

    def test_an_undo_with_no_pair_takes_the_lines_gained_since_off_the_count(self):
        self.second(event("ran"), event("ran"))
        self.write("wait-lead.json", {"read": 2})
        self.apply()
        self.add(json.dumps(event("ran")).encode() + b"\n")
        self.write("wait-lead.json", {"read": 3})
        self.write("wait-a.json", {"read": 1})
        self.undo()
        self.assertEqual((self.read("wait-lead.json"), self.read("wait-a.json")), ({"read": 2}, {"read": 1}))


class Undoes(Format3):
    def test_a_work_item_from_before_the_move_stays_and_a_list_with_a_path_is_refused(self):
        self.second()
        self.write("runs/shop--K-2/work-item.json", {"title": "before"})
        before = self.snap()
        self.apply()
        at = self.last() / LIST
        whole = at.read_text()
        for name in ("../work-item.json", "*.json", 1):
            at.write_text(json.dumps(json.loads(whole) | {"others": [name]}))
            self.stops("`others` holds what is no name of a file", "Nothing is written.")
        at.write_text(whole)
        self.undo()
        self.assertEqual(self.snap(), before)

    def test_an_undo_cut_off_by_the_script_of_the_first_move_can_be_finished(self):
        self.small()
        before = self.snap()
        backup = self.first_move()
        writes = self.cut(None, "--undo", str(backup), "--apply")
        self.assertEqual(self.snap(), before)
        for stop in range(1, len(writes)):
            self.fresh()
            self.small()
            before = self.snap()
            backup = self.first_move()
            self.assertIsNone(self.cut(stop, "--undo", str(backup), "--apply"))
            if (self.root / "undo.json").exists():
                mark = self.read("undo.json")
                del mark["waits"]
                self.write("undo.json", mark)
                self.undo(backup)
                self.assertEqual({name: one for name, one in self.snap().items() if not name.endswith(move_state.SPARE)}, before, stop)

    def test_an_undo_gives_the_state_before_this_run_back_and_then_one_of_the_first_move_does(self):
        self.small()
        self.write(TICKET, OLD[TICKET])
        first = self.snap()
        backup = self.first_move()
        self.write("sizes.json", OLD["sizes.json"])
        os.utime(self.root / MOVED, ns=(5, 1_700_000_000_123_456_789))
        second = self.snap()
        self.apply()
        latest = self.root / self.read(MOVED)["backup"]
        self.stops("it isn't from the last move", backup=backup)
        self.undo(latest)
        self.assertEqual(self.snap(), second)
        self.assertIn("is done, so nothing changes", self.undo(latest))
        self.undo(backup)
        self.assertEqual(self.snap(), first | self.snapped("sizes.json"))

    def test_a_first_backup_that_is_gone_stops_neither(self):
        self.second()
        self.write(MOVED, {"at": "x", "backup": "before-move-gone"})
        before = self.snap()
        self.apply()
        self.undo()
        self.assertEqual(self.snap(), before)

    def test_what_came_since_in_format_3_is_saved_and_goes_and_what_the_old_code_reads_stays(self):
        self.second()
        (self.root / "landed.json").unlink()
        before = self.snap()
        self.apply()
        self.write("runs/shop--K-8.json", {"format": 3})
        self.write("landed.json", {"u": {"head": "a"}})
        self.write("sizes.json", {})
        self.write("runs/shop--K-9.json", {"format": 2})
        stay = self.snapped("runs/shop--K-9.json")
        self.undo()
        found, saved = self.split()
        self.assertEqual((found, sorted(saved)), (before | stay, ["landed.json", "runs/shop--K-8.json", "sizes.json"]))

    def test_a_run_cut_off_at_any_write_can_be_finished_and_undone(self):
        def start():
            self.fresh()
            self.second()
            self.sends(1, 2, 3)
            self.write(MOVED, {"at": "x", "backup": "before-move-20251225-030000"})
            (self.root / "before-move-20251225-030000").mkdir()
            self.write(f"before-move-20251225-030000/{LIST}", {"files": []})
            return self.snap()

        start()
        writes = self.cut(None, "--apply")
        plain = lambda: {name: re.sub(rb"/state\d+/", b"/", data) for name, data in self.moved_tree().items()}
        whole = plain()
        listed = next(n for n, one in enumerate(writes) if str(one).endswith(LIST))
        self.assertGreater(len(writes), 20)
        for stop in range(len(writes)):
            for finish in (True, False):
                before = start()
                self.assertIsNone(self.cut(stop, "--apply"))
                (cut,) = [one for one in self.root.glob("before-move-*") if not one.name.endswith("-030000")]
                if finish:
                    self.apply()
                    self.assertEqual(plain(), whole, stop)
                said = self.undo(cut)
                self.assertEqual("cut off before it changed a file" in said, not finish and stop <= listed, stop)
                self.assertEqual({name: one for name, one in self.snap().items() if not name.endswith(move_state.SPARE)}, before, (stop, finish))

    def test_an_undo_cut_off_at_any_write_ends_with_the_old_moved_json(self):
        def start():
            self.fresh()
            self.second()
            self.write(MOVED, {"at": "x", "backup": "gone"})
            before = self.snap()
            self.apply()
            return before, str(self.root / self.read(MOVED)["backup"])

        _, backup = start()
        for stop in range(len(self.cut(None, "--undo", backup, "--apply"))):
            before, backup = start()
            self.assertIsNone(self.cut(stop, "--undo", backup, "--apply"))
            self.undo(backup)
            self.assertEqual(self.snap(), before, stop)


class Refuses(Format3):
    def test_a_state_it_cant_move_is_named_and_nothing_is_written(self):
        cases = [
            *((name, text, f"{name}: can't be read") for name in OLD for text in ("", '{"half": ')),
            ("runs/shop--K-1/work-item.json", "{}", f"{TICKET} -> runs/shop--K-1/work-item.json: runs/shop--K-1/work-item.json is already there"),
            ("sizes.json", '{"a": {"ticket": 1, "work_item": 2}}', "sizes.json: can't be read: two keys become one: ticket"),
            (LOG, '{"phase": 1, "stage": 2}\n', "line 1: two keys become one: phase"),
            ("runs/shop--K-2.json", '{"format": 1}', "Some run files have format 1 and some format 2"),
            ("runs/shop--K-2.json", '{"format": 4}', "it has run format 4"),
            (MOVED, '{"at": "x", "backup": "y", "format": 4}', "it has format 4"),
            (MOVED, '{"at": "x", "backup": "y", "format": true}', "it has format True"),
        ]
        for name, text, said in cases:
            with self.subTest(name=name, text=text):
                self.fresh()
                self.second()
                self.write(name, text)
                self.refused(said, "Nothing is written.")

    def test_a_first_move_left_half_done_is_named_with_the_undo_to_run(self):
        self.small()
        before = self.snap()
        backup = self.first_move()
        (self.root / MOVED).unlink()
        said = f"--undo {backup.name} --apply"
        self.refused("The move to format 2 was cut off", said)
        self.assertIn(said, self.main()[1])
        self.undo(backup)
        self.assertEqual(self.snap(), before)

    def test_apply_waits_for_the_new_code_here_and_on_main_and_an_undo_doesnt(self):
        self.second()
        store = self.temp / move_state.CODE / "store.py"
        store.parent.mkdir(parents=True)
        git = self.bin / "git"
        with mock.patch.object(move_state, "locks", LOCKS), mock.patch.object(move_state, "CHECKOUT", self.temp):
            for here, script, said in (("2", "echo 'FORMAT = 3'", "store.py has format 2"), ("3", "echo 'FORMAT = 2'", "origin/main, as last fetched, has format 2"), ("3", "echo no such ref >&2; exit 128", "no such ref"),
                                       ("3", "echo", "no answer"), ("3", None, "git can't say"), (None, "echo 'FORMAT = 3'", "has no format")):
                store.unlink(missing_ok=True)
                git.unlink(missing_ok=True)
                if here:
                    store.write_text(f"X = 1\nFORMAT = {here}  # why\n")
                if script:
                    git.write_text(f"#!/bin/sh\n{script}\n")
                    git.chmod(0o755)
                self.refused("#1315 (Switch the saved files to the new names and drop the old)", said)
                self.assertFalse((self.root / "lock").exists())
                self.assertIn(said, self.main()[1])
            store.write_text("FORMAT = 3\n")
            self.assertIn("the lock on --apply is off", self.main()[1])
            self.apply()
            git.unlink()
            self.undo()


    def test_a_local_branch_or_tag_named_origin_main_never_opens_the_lock(self):
        (self.bin / "git").symlink_to(GIT)
        git = lambda *args: subprocess.run([GIT, "-C", str(self.temp), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True, capture_output=True)
        store = self.temp / move_state.CODE / "store.py"
        store.parent.mkdir(parents=True)
        git("init", "-q")
        for number in (2, 3):
            store.write_text(f"FORMAT = {number}\n")
            git("add", str(store))
            git("commit", "-qm", str(number))
        with mock.patch.object(move_state, "CHECKOUT", self.temp):
            for kind in ("tag", "branch"):
                git("update-ref", "refs/remotes/origin/main", "HEAD~1")
                git(kind, "origin/main")
                self.assertIn("origin/main, as last fetched, has format 2", "\n".join(LOCKS()), kind)
                git("update-ref", "refs/remotes/origin/main", "HEAD")
                self.assertEqual(LOCKS(), [], kind)


class Config(Format3):
    def edits(self, text, **tables):
        """What the dry run says of this config, after the path."""
        path = self.temp / "home/.config/workshop/config.toml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        load = move_state.load
        with mock.patch.object(move_state, "load", lambda folder: load(folder) | tables):
            out = self.main()[1]
        self.assertNotIn("s3cret", out)
        return re.findall(rf"^Change by hand: {re.escape(str(path))}:(.*)$", out, re.MULTILINE)

    def test_a_value_goes_by_its_key_and_no_token_is_printed(self):
        values = {"stage=ticket": "work item", "kinds=ticket": "item"}
        for broken in ("", "[broken\n"):
            text = f'{broken}token = "s3cret"\nstage = "ticket"  # s3cret\n# stage = "ticket"\nother = "ticket"\none = {{ token = "s3cret", stage = "ticket" }}\nkinds = [\n  "s3cret",\n  "ticket",\n]\npause_new_at = "s3cret"\n'
            at = 1 if broken else 0
            self.assertEqual(self.edits(text, config_values=values), [f"{2 + at}: `ticket` under `stage` becomes `work item`", f"{5 + at}: `ticket` under `stage` becomes `work item`",
                                                                      f"{8 + at}: `ticket` under `kinds` becomes `item`", f"{10 + at}: `pause_new_at` becomes `hold_new_at`"])

    def test_it_prints_each_old_name_that_doctor_does(self):
        for old, new in doctor.OLD_KEYS.items():
            self.assertEqual(self.edits(f"{old} = 1\n"), [f"1: `{old}` becomes `{new}`"])
        code = "".join(path.read_text(encoding="utf-8") for path in Path(doctor.__file__).parent.rglob("*.py"))
        keys = {"prepare", *re.findall(r'"(\w*pipeline)"', code)}
        self.assertGreater(len(keys), 6)
        for old, new in pipeline.RENAMED.items():
            for key in keys:
                self.assertTrue(list(doctor.old_settings({key: old}, "repos.shop")))
                self.assertEqual(self.edits(f'{key} = "{old}"\n'), [f"1: `{old}` under `{key}` becomes `{new}`"])
            path = self.temp / f"home/.config/workshop/repos/shop/pipelines/{old}.toml"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("")
            self.assertIn(f"Change by hand: {path}: its name becomes {new}.toml", self.main()[1])

    def test_each_word_printed_from_the_config_is_always_a_name_in_the_tables(self):
        tables = move_state.load(move_state.TABLES)
        names = {word for section in tables.values() for pair in section.items() for one in pair for word in (one, *one.split("="))}
        rand = random.Random(1)
        for _ in range(60):
            words = [*rand.sample(sorted(names), 6), "s3cret-a", "s3cret", "pipeline", "prepare"]
            pick = lambda: rand.choice(words)
            text = "".join(rand.choice(['{} = "{}"\n', '"{}" = ["{}", \'{}\']\n', "[{}.{}]\n", '{} = {{ {} = "{}" }}\n', '{} = "{}\n', "# {} = '{}'\n"]).format(pick(), pick(), pick()) for _ in range(12))
            for said in self.edits(text):
                self.assertLessEqual(set(re.findall(r"`([^`]*)`", said)), names, text)


class Rules(Format3):
    """Each rule on inputs made from a fixed seed."""

    STEPS, KINDS, made = base.Rules.STEPS, base.Rules.KINDS, base.Rules.made

    def setUp(self):
        super().setUp()
        for name in ("sync", "fsync"):  # no rule here is about a crash, and the disk takes most of the time
            patch = mock.patch.object(os, name, lambda *_: None)
            patch.start()
            self.addCleanup(patch.stop)

    def value(self, deep=3):
        """JSON whose keys and texts are names of the rows, or not."""
        pick = self.rand.choice
        words = ["ticket", "tickets", "told", "phase", "notes", "asks", "sha", "looked", "ran", "x"]
        if not deep or self.rand.random() < 0.3:
            return pick([*words, 1, None, True, "caf\u00e9"])
        return {word: self.value(deep - 1) for word in self.rand.sample(words, 3)} if self.rand.random() < 0.7 else [self.value(deep - 1) for _ in range(2)]

    def dict_of(self):
        return {word: self.value() for word in self.rand.sample(["ticket", "tickets", "told", "notes", "asks", "u", "looked"], 4)}

    def start(self, seed, number):
        """A state in this format, with pairs in the log and places anywhere in it."""
        self.rand = random.Random(seed)
        pick = self.rand.choice
        if number == 1:
            self.made(seed)
        else:
            self.fresh()
            for n in range(3):
                self.run_2(f"K-{n}", told=self.value(), more=self.value())
            if pick([True, False]):
                self.write(MOVED, {"at": "x", "backup": "gone"})
        for name in OLD:
            if pick([True, True, False]):
                self.write(name, self.dict_of())
        self.write("runs/shop--K-1/answers.md", f"{self.at('ticket.json')} ticket.json\n")
        log = self.read(LOG) if number == 1 else []
        for n in range(16):
            log.append(pick([NO, SENT, SENT, event(pick(["ran", "went", "ready"]), phase=self.value())]) | {"key": pick(["K-1", "K-2"])})
        self.write(LOG, [one | {"n": n} for n, one in enumerate(log)])
        past, start, live = sorted(self.rand.choices(range(len(log) + 1), k=3))
        self.sends(past, start, live)

    def test_a_move_and_its_undo_always_give_each_file_back(self):
        for number in (1, 2):
            for seed in range(30):
                self.start(seed, number)
                before = self.snap()
                self.apply()
                once = self.snap()
                self.apply()
                self.assertEqual(self.snap(), once)
                self.undo()
                self.assertEqual(self.snap(), before, (number, seed))

    def test_a_moved_file_always_holds_what_the_code_reads_in_the_old_one(self):
        def reads(name):
            mine = tuple(row for row in SAMPLE if row.file.count("/") == name.count("/"))  # the store never reads a file in the folder of a run by the rows of a run
            with mock.patch.object(saved_names, "ROWS", mine):
                return saved_names.reader(name)(self.read(name))

        for seed in range(40):
            self.start(seed, 2)
            read = {name: reads(name) for name in self.snap() if name.endswith(".json") and name not in (MOVED, OTEL)}
            old = self.read(LOG)
            self.apply()
            for name, want in read.items():
                self.assertEqual(self.read(name.replace("ticket.json", "work-item.json")), want | ({"format": 3} if name.count("/") == 1 and name.startswith("runs/") else {}), (seed, name))
            merged = json.loads((self.last() / LIST).read_text())["merged"]
            pairs = {n for pair in merged for n in pair[:2]}
            seconds = {second for _, second, _ in merged}
            self.assertEqual([one for one in self.read(LOG) if one["n"] not in seconds], [saved_names.reader(EVENTS)(one) for n, one in enumerate(old) if n not in pairs], seed)

    def test_one_run_from_format_1_is_always_a_move_to_2_and_then_to_3(self):
        for seed in range(30):
            found = []
            for steps in (1, 2):
                self.start(seed, 1)
                if steps == 2:
                    self.first_move()
                    was, now = (self.root / "before-move-20251225-030000" / LOG).read_bytes(), (self.root / LOG).read_bytes()
                    (self.root / OTEL).write_bytes(move_state.shifted((self.root / OTEL).read_bytes(), was, now))
                self.apply()
                found.append({name: data.replace(str(self.root).encode(), b"") for name, data in self.moved_tree().items() if name != OTEL})  # its places go by the length of the root in the log
                state, ends = self.read(OTEL), move_state.line_ends((self.root / LOG).read_bytes())
                found[-1][OTEL] = [ends.index(state[name]) for name in move_state.PLACES]
            self.assertEqual(*found, seed)

    def test_a_wait_always_tells_each_event_once_over_a_move_and_an_undo(self):
        def wait(end):
            """Reads this far, or to the end, and tells what a Lead hears of. A no is in neither of its two forms."""
            state, events = self.read("wait-lead.json"), Log(self.root / LOG).read()
            end = min(max(end, state["read"]), len(events))
            told.extend(one["n"] for one in events[state["read"]:end] if one["type"] == "ready")
            self.write("wait-lead.json", state | {"read": end})

        merged = 0
        for seed in range(150):
            self.start(seed, 2)
            log = [one | {"type": "ready"} if one["type"] in ("ran", "went") else one for one in self.read(LOG)]
            text = lambda lines: "".join("\n" * self.rand.choice([0, 0, 1]) + json.dumps(one) + "\n" for one in lines)
            self.write(LOG, text(log))
            self.sends(*sorted(self.rand.choices(range(len(log) + 1), k=3)))
            self.write("wait-lead.json", {"read": 0})
            told = []
            wait(self.rand.randint(0, 16))
            self.apply()
            merged += len(json.loads((self.last() / LIST).read_text())["merged"])
            if self.rand.random() < 0.5:
                self.add(text([event("ready", n=99)]).encode())
            wait(self.rand.randint(0, 17))
            if self.rand.random() < 0.7:
                self.undo()
            wait(99)
            self.assertEqual(sorted(n for n in told if n != 99), [one["n"] for one in log if one["type"] == "ready"], seed)
            self.assertLessEqual(told.count(99), 1, seed)
        self.assertGreater(merged, 100)

    def test_each_event_always_goes_out_once_over_a_move_and_an_undo(self):
        """An event in a merged line has gone out with it. One that went out before the merge can go out again in that line."""
        def send(*cursors):
            state, log = self.read(OTEL), (self.root / LOG).read_bytes()
            for cursor in cursors:
                end = state["start"] if cursor == "past" else len(log)
                for line in log[state[cursor]:end].splitlines():
                    sent.append(json.loads(line)["n"])
                state[cursor] = max(end, state[cursor])
            self.write(OTEL, state)

        for seed in range(150):
            self.start(seed, 2)
            state, log = self.read(OTEL), (self.root / LOG).read_bytes()
            sent = [json.loads(line)["n"] for part in (log[:state["past"]], log[state["start"]:state["live"]]) for line in part.splitlines()]
            self.apply()
            merged = json.loads((self.last() / LIST).read_text())["merged"]
            send(*self.rand.sample(["past", "live"], self.rand.randint(0, 2)))
            is_undone = self.rand.random() < 0.7
            if is_undone:
                self.undo()
            send("past", "live")
            self.assertEqual(len(sent), len(set(sent)), seed)
            firsts = {first: second for first, second, _ in merged}
            self.assertEqual({n for n in range(16) if n not in sent and firsts.get(n) not in sent}, set(), seed)


if __name__ == "__main__":
    unittest.main()
