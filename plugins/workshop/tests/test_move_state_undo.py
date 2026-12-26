import isolation  # noqa: F401
import contextlib
import errno
import fcntl
import io
import json
import os
import random
import unittest
from types import SimpleNamespace
from unittest import mock

import test_move_state as base
import test_otel
from workshop.features import otel
from workshop.store import Store

move_state = base.move_state
OTEL, EVENTS, UNDO, MOVED = "otel.json", "events.jsonl", "undo.json", "moved.json"
MARKED = "Finish the undo first, with --undo "


class Undo(base.State):
    def line(self, n):
        """A line of the log that a move changes, told from others by its key. The old names in it come from `small`."""
        return json.dumps(self.model | {"key": f"N-{n}"}).encode() + b"\n"

    def state(self, lines=4):
        """The state of `small`, with a longer log and an `otel.json` whose places are in three parts of it."""
        self.small()
        self.model = self.read(EVENTS)[0]
        (self.root / EVENTS).write_bytes(b"".join(self.line(n) for n in range(lines)))
        self.write("runs/shop--K-1/tasks.md", "No path.\n")
        self.sends(1, 2, 3)

    def sends(self, past, start, live, **more):
        ends = move_state.line_ends((self.root / EVENTS).read_bytes())
        self.write(OTEL, {"id": "ab", "start": ends[start], "live": ends[live], "past": ends[past], "behind": {}} | more)

    def add(self, data):
        with (self.root / EVENTS).open("ab") as log:
            log.write(data)

    def last(self):
        """The backup that isn't undone yet."""
        (found,) = move_state.not_undone(self.root)
        return found

    def snap(self):
        """Path, bytes, mode and time of each file, apart from the backups and `lock`."""
        found = {}
        for path in self.root.rglob("*"):
            name = str(path.relative_to(self.root))
            if path.is_file() and name != "lock" and not name.startswith(move_state.BACKUP):
                found[name] = (path.read_bytes(), path.stat().st_mode & 0o777, path.stat().st_mtime_ns)
        return found

    def snapped(self, *names):
        return {name: one for name, one in self.snap().items() if name in names}

    def split(self):
        """The state, and what the undo saved, by its path in the folder of saved copies."""
        found, saved = self.snap(), {}
        for name in [name for name in found if name.startswith(move_state.AFTER)]:
            saved[name.split("/", 1)[1]] = found.pop(name)[0]
        return found, saved

    def undo(self, backup=None):
        code, out = self.main("--undo", str(backup or self.last()), "--apply")
        self.assertEqual(code, 0, out)
        return out

    def stops(self, *said, backup=None, preview=True):
        """The undo stops, with and without --apply, and changes nothing."""
        backup, before = str(backup or self.last()), self.snap()
        for args in (("--undo", backup), ("--undo", backup, "--apply")) if preview else (("--undo", backup, "--apply"),):
            code, out = self.main(*args)
            self.assertEqual(code, 1, out)
            for one in said:
                self.assertIn(one, out)
            self.assertEqual(self.snap(), before)

    def renamed(self):
        """The old and new path of each file that took a new name."""
        return [(entry["old"], entry["new"]) for entry in self.list_of()["files"] if entry["old"] != entry["new"]]

    def list_of(self):
        return json.loads((self.last() / move_state.LIST).read_text())

    def cut(self, stop, *args):
        """Runs the script up to its nth change of a file name, by any call, and says how many it made."""
        made = []

        def through(real):
            def call(*args, **kwargs):
                if len(made) == stop:
                    raise KeyboardInterrupt
                made.append(args[-1])
                return real(*args, **kwargs)
            return call

        with contextlib.ExitStack() as stack:
            for name in ("replace", "rename", "unlink", "remove", "link", "symlink", "truncate", "rmdir"):
                stack.enter_context(mock.patch.object(os, name, through(getattr(os, name))))
            try:
                self.main(*args)
            except KeyboardInterrupt:
                return None
        return made

    def spoil(self, rand=None):
        """Changes the state after a move in each way, or in some with `rand`. Gives what must be kept, and the files that stay as they are."""
        old, new = zip(*self.renamed())
        keep, stay = [], {}
        does = lambda: rand is None or rand.random() < 0.6
        if does():
            self.add(self.line(90) + b'{"half": ')
            keep.append(self.line(90) + b'{"half": ')
        if does():
            self.write(new[0], "Changed.\n")
            keep.append(b"Changed.\n")
        if does():
            (self.root / new[1]).unlink()
        if does():
            self.write(old[1], "Taken.\n")
            keep.append(b"Taken.\n")
        if does():
            self.write("runs/shop--K-8.json", {"format": 2, "n": 8})
            keep.append((self.root / "runs/shop--K-8.json").read_bytes())
        for name, content in (("runs/shop--K-9.json", {"format": 1}), ("runs/shop--K-1/later.md", "Later.\n")):
            if does():
                self.write(name, content)
                stay |= self.snapped(name)
        return keep, stay

    def is_kept(self, keep, at):
        found = [data for name, (data, _, _) in self.snap().items() if name != UNDO]
        for one in keep:
            self.assertTrue(any(one in data for data in found), (at, one))


class PutsBack(Undo):
    def test_alone_it_prints_each_file_and_changes_nothing_and_with_apply_it_puts_them_back(self):
        self.state()
        report = self.root / "runs/shop--K-1.json"
        report.chmod(0o640)
        os.utime(report, ns=(5, 1_700_000_000_123_456_789))
        before = self.snap()
        self.apply()
        moved, backup = self.snap(), self.last()
        names = [(entry["old"], entry["new"]) for entry in self.list_of()["files"]]
        code, out = self.main("--undo", str(backup))
        self.assertEqual((code, self.snap()), (0, moved))
        for old, new in names:
            self.assertIn(f"Put back: {new} -> {old}\n" if old != new else f"Put back: {old}\n", out)
        self.assertIn(f"Would put back {len(names)} files.", out)
        copies = self.tree(backup)
        self.assertIn(f"Put back {len(names)} files.", self.undo())
        self.assertEqual(self.snap(), before)
        self.assertEqual({name: data for name, data in self.tree(backup).items() if name != move_state.UNDONE}, copies)

    def test_it_takes_the_bare_name_and_refuses_what_is_no_backup(self):
        self.state()
        before = self.snap()
        self.apply()
        name = self.last().name
        (self.temp / name).mkdir()
        for wrong in (str(self.temp / name), "runs", "/", "before-move-none", str(self.root), f"../workshop/{name}/.."):
            self.stops("it's no backup of a move", backup=wrong)
        self.undo(name)
        self.assertEqual(self.snap(), before)

    def test_a_backup_that_isnt_from_the_last_move_is_refused(self):
        self.state()
        self.apply()
        first = self.last()
        self.undo()
        self.apply()
        self.stops("it isn't from the last move", backup=first)
        self.cut(4, "--undo", str(self.last()), "--apply")
        self.stops("The undo of another backup was cut off", backup=first)

    def test_a_finished_undo_says_so_and_never_takes_the_lock(self):
        self.state()
        self.apply()
        backup = self.last()
        self.undo()
        self.add(self.line(5))
        before = self.tree()
        with (self.root / "lock").open("a") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            self.assertIn("is done, so nothing changes", self.undo(backup))
        self.assertEqual(self.tree(), before)

    def test_a_later_move_is_a_fresh_one_even_in_the_same_second(self):
        self.state()
        before = self.snap()
        with mock.patch.object(move_state.time, "strftime", return_value="20261225-030000"):
            backups = []
            for _ in range(3):
                self.apply()
                backups.append(self.last().name)
                self.undo()
                self.assertEqual(self.snap(), before)
        self.assertEqual(len(set(backups)), 3)

    def test_the_undo_needs_no_table(self):
        self.state()
        before = self.snap()
        self.apply()
        with mock.patch.object(move_state, "TABLES", self.temp / "none"):
            self.undo()
        self.assertEqual(self.snap(), before)


class Since(Undo):
    def test_new_lines_are_counted_and_saved_before_they_go(self):
        same = b'{"type": "ready", "n": 1}\n'
        half = b'{"type": "ready", "n": 2}\n{"ha'
        for log in (None, b"", same):
            self.fresh()
            self.state()
            if log is not None:
                (self.root / EVENTS).write_bytes(log)
                self.sends(0, 0, 0)
            before = self.snap()
            self.apply()
            self.add(half)
            self.assertIn("lines gained since the move, which go: 2.", self.undo())
            self.assertEqual(self.split(), (before, {"new-events.jsonl": half}))

    def test_a_log_made_since_goes_with_its_lines_saved(self):
        self.small()
        (self.root / EVENTS).unlink()
        before = self.snap()
        self.apply()
        self.write(EVENTS, "{}\n")
        self.assertIn("which go: 1.", self.undo())
        self.assertEqual(self.split(), (before, {"new-events.jsonl": b"{}\n"}))

    def test_a_changed_log_is_saved_whole_and_one_that_is_gone_comes_back(self):
        self.state()
        before = self.snap()
        self.apply()
        self.write(EVENTS, "{}\n{}\n{}\n{}\n{}\n")
        self.assertIn(f"{EVENTS}: changed since the move. Lines gained: 1.", self.undo())
        self.assertEqual(self.split(), (before, {EVENTS: b"{}\n" * 5}))
        self.apply()
        for name in (EVENTS, OTEL):
            (self.root / name).unlink()
        self.assertIn(f"{EVENTS}: gone since the move", self.undo())
        self.assertEqual(self.split()[0], {name: one for name, one in before.items() if name != OTEL})

    def test_each_file_changed_gone_or_made_since_is_named_and_what_would_be_lost_is_saved(self):
        self.state()
        before = self.snap()
        self.apply()
        (old, new), (old_1, new_1) = self.renamed()
        keep, stay = self.spoil()
        backup = self.last()
        preview = self.main("--undo", str(backup))[1]
        out = self.undo()
        for said in (f"{new}: changed since the move.", f"{new_1}: gone since the move.", f"{old_1}: made since the move, under an old name.",
                     "runs/shop--K-8.json: made since the move, and the old workshop can't read it, so it goes.", "runs/shop--K-9.json: made since the move, in the old format. It stays.",
                     "runs/shop--K-1/later.md: made since the move. It stays."):
            self.assertIn(said, out)
            self.assertIn(said, preview)
        self.assertNotIn("tasks.md", out)
        found, saved = self.split()
        self.assertEqual(found, before | stay)
        self.assertEqual(saved, {"new-events.jsonl": keep[0], new: b"Changed.\n", old_1: b"Taken.\n", "runs/shop--K-8.json": keep[3]})
        (after,) = self.root.glob(f"{move_state.AFTER}*")
        self.assertEqual((after.name, after.stat().st_mode & 0o777), (backup.name.replace(move_state.BACKUP, move_state.AFTER), 0o700))
        out = self.apply()
        self.assertNotIn(move_state.AFTER, out)
        self.assertEqual(self.split()[1], saved)

    def test_a_changed_run_file_is_saved_and_one_nobody_can_read_goes(self):
        self.state()
        before = self.snap()
        self.apply()
        self.write("runs/shop--K-1.json", {"format": 2, "n": 1})
        self.write("runs/shop--K-7.json", "{")
        self.undo()
        found, saved = self.split()
        self.assertEqual((found, sorted(saved)), (before, ["runs/shop--K-1.json", "runs/shop--K-7.json"]))


class Stops(Undo):
    def test_a_missing_or_damaged_copy_stops_it_also_after_a_cut_off(self):
        for cut in (None, 1, 4):
            for name in ("runs/shop--K-1.json", EVENTS, OTEL):
                for harm in (lambda path: path.unlink(), lambda path: path.write_text("x")):
                    self.fresh()
                    self.state()
                    self.apply()
                    if cut:
                        self.cut(cut, "--undo", str(self.last()), "--apply")
                    harm(self.last() / name)
                    self.stops(f"{name}: the copy is ")

    def test_a_list_that_is_half_written_of_a_wrong_type_or_too_old_is_named(self):
        self.state()
        self.apply()
        path = self.last() / move_state.LIST
        whole = path.read_text()
        entry = json.loads(whole)["files"][0]
        bad = lambda **more: json.dumps(json.loads(whole) | more)
        for text, said in (
            (whole[:50], "can't be read"), ("[]", "wrong type"), (bad(files={}), "`files`"), (bad(files=[1]), "wrong type"), (bad(kept=[1]), "`kept`"), (bad(events_size="1"), "`events_size`"),
            (bad(events_size=1), "`events_size`"), (json.dumps({key: value for key, value in json.loads(whole).items() if key != "kept"}), "`kept` is missing"),
            (bad(files=[{"old": entry["old"]}]), "`new` is missing"), (bad(files=[entry, entry]), "there twice"),
            *((bad(files=[entry | {"old": out, "new": out}]), "no path that a move writes") for out in ("../out.json", "/etc/out.json", "runs/../out.json", "runs/../../out.md", "lock", "runs//a.json", "runs/a\0.json",
                                                                                                                           "runs/a/b/c.json", "runs/../a/b.json", "workstreams/../record.json", "workstreams/a/x.json", "a/sizes.json", "moved.json")),
            *((bad(merged=pairs), "`merged` holds a wrong type") for pairs in ([1], [[1, 0, 1]], [[0, 1, 2]], [[0, "1", 0]])),
        ):
            path.write_text(text)
            self.stops(said)
        path.unlink()
        self.stops("can't be read")

    def test_a_link_in_place_of_a_moved_file_or_its_folder_stops_it(self):
        (self.temp / "elsewhere").mkdir()
        for name in ("runs/shop--K-1.json", EVENTS, OTEL, "runs/shop--K-1", "runs"):
            self.fresh()
            self.state()
            self.apply()
            path = self.root / name
            path.rename(self.temp / "elsewhere" / f"{self.count}")
            path.symlink_to(self.temp / "elsewhere" / f"{self.count}")
            self.stops("is a link", "Nothing is written.")

    def test_it_refuses_while_workshop_runs(self):
        self.state()
        self.apply()
        self.systemctl("echo active")
        self.stops("the timer, workshop-tick.timer, is active", preview=False)
        self.systemctl("echo inactive; exit 3")
        for pid, said, words in ((20, "the board", ("python3", "-m", "workshop", "board")), (21, "an agent, shop--K-1", ("claude", "--add-dir", f"{self.root}/runs/shop--K-1"))):
            self.process(pid, *words)
            self.stops(f"{said} (process {pid})", preview=False)

    def test_each_lock_in_other_hands_stops_a_move_and_an_undo_and_is_held_to_the_last_write(self):
        def holding(*args):
            seen = []

            def look(real):
                def call(*given, **more):
                    for name in ("lock", "otel.lock"):
                        with (self.root / name).open("a") as mine, self.assertRaises(BlockingIOError):
                            fcntl.flock(mine, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    seen.append(given)
                    return real(*given, **more)
                return call

            with mock.patch.object(os, "replace", look(os.replace)), mock.patch.object(os, "unlink", look(os.unlink)):
                self.assertEqual(self.main(*args)[0], 0)
            self.assertTrue(seen)

        self.state()
        for name in ("lock", "otel.lock"):
            (self.root / name).touch()
        for args in (("--apply",), ("--undo", "", "--apply")):
            args = tuple(one or str(self.last()) for one in args)
            for name in ("lock", "otel.lock"):
                before = self.snap()
                with (self.root / name).open("a") as held:
                    fcntl.flock(held, fcntl.LOCK_EX)
                    code, out = self.main(*args)
                self.assertEqual((code, self.snap()), (1, before), out)
                self.assertIn(f"Another process has the lock, {self.root / name}", out)
            holding(*args)

    def test_it_never_makes_the_lock_of_a_send(self):
        self.state()
        self.apply()
        self.undo()
        self.assertFalse((self.root / "otel.lock").exists())

    def test_a_full_disk_says_how_to_finish(self):
        self.state()
        before = self.snap()
        self.apply()
        with mock.patch.object(os, "fsync", side_effect=[None, None, OSError(errno.ENOSPC, "No space left on device")]):
            code, out = self.main("--undo", str(self.last()), "--apply")
        self.assertEqual(code, 1)
        self.assertIn(f"The undo isn't whole. Run it again, with --undo {self.last().name} --apply", out)
        self.undo()
        self.assertEqual(self.snap(), before)

    def test_a_file_changed_while_it_runs_is_left_and_the_next_undo_saves_it(self):
        self.state()
        before = self.snap()
        self.apply()
        (_, new), _ = self.renamed()
        real = move_state.Undo.write

        def late(todo):
            self.write(new, "Late.\n")
            real(todo)

        with mock.patch.object(move_state.Undo, "write", late):
            code, out = self.main("--undo", str(self.last()), "--apply")
        self.assertEqual(code, 1)
        self.assertIn(f"{new}: changed while the script ran", out)
        self.undo()
        self.assertEqual(self.split(), (before, {new: b"Late.\n"}))


class Cuts(Undo):
    def test_an_undo_cut_off_at_any_write_ends_as_one_whole_undo_and_loses_nothing(self):
        def start():
            self.fresh()
            self.state()
            before = self.snap()
            self.apply()
            keep, stay = self.spoil()
            ends = move_state.line_ends((self.root / EVENTS).read_bytes())
            sent = self.read(OTEL) | {"live": ends[5], "rejected": 1}
            self.write(OTEL, sent)
            olds = move_state.line_ends(before[EVENTS][0])
            then = json.dumps(sent | {"past": olds[1], "start": olds[2], "live": olds[4]}, indent=2).encode()
            return before | stay | {OTEL: (then, *self.snap()[OTEL][1:])}, [*keep, self.snap()[OTEL][0]], str(self.last())

        want, keep, backup = start()
        writes = self.cut(None, "--undo", backup, "--apply")
        found, saved = self.split()
        self.assertEqual((found, len(saved)), (want, 5))
        self.assertEqual(writes[-1], self.root / UNDO)
        self.assertGreater(len(writes), 15)
        for stop in range(len(writes)):
            want, keep, backup = start()
            self.assertIsNone(self.cut(stop, "--undo", backup, "--apply"))
            self.is_kept(keep, stop)
            if stop:
                self.refused(MARKED)
                self.assertIn(MARKED, self.main()[1])
                runs = json.loads((self.root / "runs/shop--K-1.json").read_text())
                backs = [str(path) for path in writes[:stop] if str(path).endswith("runs/shop--K-1.json") and move_state.BACKUP not in str(path)]
                self.assertEqual(runs.get("format"), 1 if backs else 3, stop)
            self.undo(backup)
            found, again = self.split()
            self.assertEqual(found, want, stop)
            self.assertEqual(sorted(again), sorted(saved), stop)
            self.is_kept(keep, stop)

    def test_a_file_changed_again_after_a_cut_off_never_takes_the_place_of_a_saved_copy(self):
        self.state()
        self.apply()
        (_, new), _ = self.renamed()
        self.write(new, "First.\n")
        backup = str(self.last())
        self.cut(2, "--undo", backup, "--apply")
        self.write(new, "Second.\n")
        self.undo()
        self.assertEqual(self.split()[1], {new: b"First.\n", f"{new}.2": b"Second.\n"})

    def test_what_is_saved_is_on_disk_before_a_file_changes(self):
        self.state()
        self.apply()
        self.spoil()
        done, replace, unlink = [], os.replace, os.unlink
        note = lambda real: lambda *args, **more: (done.append(str(args[-1])), real(*args, **more))[1]
        with mock.patch.object(os, "replace", note(replace)), mock.patch.object(os, "unlink", note(unlink)), mock.patch.object(os, "sync", lambda: done.append("sync")):
            self.undo()
        saves = [n for n, one in enumerate(done) if f"/{move_state.AFTER}" in one]
        first = next(n for n, one in enumerate(done) if one == str(self.root / EVENTS))
        self.assertEqual(done[:2], [str(self.root / UNDO), "sync"])
        self.assertEqual((saves[0], done[saves[-1] + 1], first), (2, "sync", saves[-1] + 2))

    def test_it_undoes_a_move_cut_off_at_any_write_after_its_list(self):
        for same in (False, True):  # whether the move had nothing to change in the log
            def start():
                self.fresh()
                self.state()
                if same:
                    self.write(EVENTS, '{"type": "ready"}\n' * 4)
                    self.sends(1, 2, 3)
                return self.snap()

            start()
            writes = self.cut(None, "--apply")
            first = next(n for n, one in enumerate(writes) if str(one).endswith(move_state.LIST)) + 1
            for stop in range(first, len(writes)):
                before = start()
                self.cut(stop, "--apply")
                if (self.root / EVENTS).read_bytes() == before[EVENTS][0]:
                    self.add(self.line(9))
                    before |= self.snapped(EVENTS)
                backup = self.last()
                self.undo()
                self.assertEqual(self.split(), (before, {}), stop)
                self.assertIn("is done", self.undo(backup))
                self.apply()

    def test_a_line_added_after_the_cut_off_move_changed_the_log_is_saved(self):
        self.state()
        before = self.snap()
        with mock.patch.object(move_state.time, "gmtime", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.main("--apply")
        self.add(self.line(9))
        self.undo()
        self.assertEqual(self.split(), (before, {"new-events.jsonl": self.line(9)}))

    def test_a_cut_off_move_still_ends_where_a_log_it_had_nothing_to_change_in_has_grown(self):
        self.state()
        self.write(EVENTS, '{"type": "ready"}\n' * 4)
        self.sends(1, 2, 3)
        with mock.patch.object(move_state, "finish", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.main("--apply")
        self.add(b"{}\n")
        self.apply()
        self.assertEqual((self.root / EVENTS).read_bytes(), b'{"type": "ready"}\n' * 4 + b"{}\n")

    def test_a_move_cut_off_before_its_list_has_nothing_to_undo(self):
        self.state()
        self.cut(2, "--apply")
        backup, before = self.last(), self.snap()
        for args in ((), ("--apply",)):
            code, out = self.main("--undo", str(backup), *args)
            self.assertEqual((code, self.snap()), (0, before))
            self.assertIn("cut off before it changed a file", out)


class Places(Undo):
    def test_places_that_were_not_used_since_come_back_byte_for_byte_and_others_are_corrected(self):
        self.state()
        self.write(OTEL, json.dumps(self.read(OTEL) | {"said": "x"}))  # one line, as no code writes it
        before = self.snap()
        self.apply()
        ends = move_state.line_ends((self.root / EVENTS).read_bytes())
        self.assertEqual(self.read(OTEL), json.loads(before[OTEL][0]) | {"past": ends[1], "start": ends[2], "live": ends[3]})
        self.undo()
        self.assertEqual(self.snap(), before)

    def test_one_made_since_stays_and_one_deleted_since_stays_gone(self):
        self.state()
        made = self.snap()
        self.apply()
        (self.root / OTEL).unlink()
        self.assertIn(f"{OTEL}: deleted since the move. It stays gone", self.undo())
        self.assertEqual(self.snap(), {name: one for name, one in made.items() if name != OTEL})
        self.apply()
        self.sends(1, 2, 3)
        self.assertIn(f"{OTEL}: made or changed since the move", self.undo())
        self.assertEqual(self.read(OTEL), json.loads(made[OTEL][0]))

    def test_one_deleted_after_a_cut_off_move_stays_gone(self):
        self.state()
        self.cut(8, "--apply")
        (self.root / OTEL).unlink()
        self.apply()
        self.assertFalse((self.root / OTEL).exists())

    def test_a_damaged_one_is_named_and_left(self):
        for text in ("{", "[]", "{}", '{"id": "a", "start": -1, "live": 0, "past": 0}', '{"id": "a", "start": 0, "live": true, "past": 0}'):
            self.fresh()
            self.state()
            self.write(OTEL, text)
            before = self.snap()
            self.assertIn(f"Left as it is: {OTEL}: it's damaged", self.apply())
            self.assertIn(f"Left as it is: {OTEL}: it's damaged", self.undo())
            self.assertEqual(self.snap(), before)

    def test_a_place_inside_a_line_or_past_the_end_stops_the_move_and_the_undo(self):
        said = (f"{OTEL}: `live` is ", f"Or delete {OTEL}", "Nothing is written.")
        for live in (3, 10_000):
            self.fresh()
            self.state()
            whole = self.read(OTEL)
            self.write(OTEL, whole | {"live": live})
            self.refused(*said)
            self.write(OTEL, whole)
            self.apply()
            self.write(OTEL, self.read(OTEL) | {"live": live})
            self.stops(*said)

    def test_each_event_kept_in_the_log_goes_out_once(self):
        server = test_otel.serve(self)
        settings = {"CLAUDE_CODE_ENABLE_TELEMETRY": "1", "OTEL_LOGS_EXPORTER": "otlp", "OTEL_EXPORTER_OTLP_ENDPOINT": f"http://127.0.0.1:{server.server_port}"}
        (self.temp / "settings.json").write_text(json.dumps({"env": settings}))
        patch = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.temp)})
        patch.start()
        self.addCleanup(patch.stop)

        def send(past=False):
            with contextlib.redirect_stdout(io.StringIO()):
                otel.consult(SimpleNamespace(store=Store(self.root)), {})
                if past:
                    otel.send_past(SimpleNamespace(store=Store(self.root)), {}, ["send-past"], None)

        for moved, undone, past in ((False, False, 3), (True, False, 1), (False, True, 2), (True, True, 1), (True, True, 2)):
            self.fresh()
            self.state()
            (self.root / OTEL).unlink()
            server.got.clear()
            send()  # it only marks where live events start
            self.add(self.line(4))
            send()
            self.add(self.line(5))
            if moved:
                self.apply()
                send(past == 1)
                self.add(self.line(6))
            if undone:
                self.apply()
                self.add(self.line(7))
                send(past == 2)
                self.undo()
                self.add(self.line(8))
            send(True)
            send(True)
            sent = [value for _, _, body, _ in server.got for one in test_otel.records(body) for value in test_otel.attributes(one).values() if str(value).startswith("N-")]
            kept = [line["key"] for line in self.read(EVENTS)]
            self.assertEqual(sorted(one for one in sent if one in kept), sorted(kept), (moved, undone, past))
            self.assertEqual(len(sent), len(set(sent)))


class Rules(Undo):
    """Each rule on inputs made from a fixed seed."""

    STEPS, KINDS, made = base.Rules.STEPS, base.Rules.KINDS, base.Rules.made

    def start(self, seed):
        self.made(seed)
        self.model = self.read(EVENTS)[0]
        rand = random.Random(seed)
        self.sends(rand.randint(0, 12), rand.randint(0, 12), rand.randint(0, 12))
        return rand

    def test_a_move_and_an_undo_always_give_the_whole_folder_back(self):
        for seed in range(25):
            self.start(seed)
            before = self.snap()
            self.apply()
            self.undo()
            self.assertEqual(self.snap(), before, seed)

    def test_an_undo_cut_off_anywhere_always_ends_as_a_whole_one_and_keeps_all(self):
        def start(seed):
            rand = self.start(seed)
            before = self.snap()
            self.apply()
            if len(self.renamed()) < 2:
                return None
            keep, stay = self.spoil(rand)
            return rand, before | stay, keep, str(self.last())

        tried = 0
        for seed in range(40):
            if not (made := start(seed)):
                continue
            rand, want, _, backup = made
            total = len(self.cut(None, "--undo", backup, "--apply"))
            found, saved = self.split()
            self.assertEqual(found, want, seed)
            _, want, keep, backup = start(seed)
            for stop in (rand.randrange(total), rand.randrange(total)):  # the second cut is in the run that finishes the first
                self.cut(stop, "--undo", backup, "--apply")
                self.is_kept(keep, (seed, stop))
            self.undo(backup)
            found, again = self.split()
            self.assertEqual((found, sorted(again)), (want, sorted(saved)), (seed, stop))
            tried += 1
        self.assertGreater(tried, 20)

    def test_each_place_always_has_as_many_lines_before_it_as_it_had(self):
        rand = random.Random(1)
        log = lambda count: b"".join(b"x" * rand.randint(0, 9) + rand.choice([b"", b"\r"]) + b"\n" for _ in range(count)) + rand.choice([b"", b"half"])
        before = lambda data, place: len(move_state.line_ends(data[:place])) - 1
        for _ in range(300):
            was, now = log(rand.randint(0, 6)), log(rand.randint(0, 6))
            state = {"id": "a", "other": [1], **{name: rand.choice(move_state.line_ends(was)) for name in move_state.PLACES}}
            new = json.loads(move_state.shifted(json.dumps(state).encode(), was, now))
            self.assertEqual([new["id"], new["other"], list(new)], ["a", [1], list(state)])
            for name in move_state.PLACES:
                self.assertEqual(before(now, new[name]), min(before(was, state[name]), before(now, len(now))), (was, now, name))
                self.assertIn(new[name], move_state.line_ends(now))


if __name__ == "__main__":
    unittest.main()
