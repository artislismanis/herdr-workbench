"""The decision log: each entry holds the hash of the one before, so a change to it shows."""

import isolation  # noqa: F401
import io
import json
import random
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from fakes import Case
from workshop import merging
from workshop.features import audit
from workshop.shell import ToolError
from workshop.store import Store

TEXT = ['"', "\\", "\n", "\r\n", "\u2028", "\0", "é", "Ж", "漢", "🎄", "\udce9", "{", "}", ', "hash": "', "a b", "", "migrations/001.sql"]


def any_text(rng):
    return "".join(rng.choice(TEXT) for _ in range(rng.randrange(6)))


def any_entry(rng):
    return {"type": "rule_hit", "repo": "r", "key": any_text(rng), "paths": [any_text(rng) for _ in range(rng.randrange(4))], f"x{any_text(rng)}": rng.choice([None, True, rng.random(), rng.randrange(10**20), any_text(rng)])}


class Logs(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.log, self.record = self.root / audit.LOG, self.root / audit.RECORD

    def fill(self, count=5):
        for number in range(count):
            audit.append(self.root, {"type": "step", "step": f"s{number}"})

    def lines(self):
        return self.log.read_bytes().splitlines(keepends=True)

    def wrong(self):
        return audit.check(self.root)[1]


class Chain(Logs):
    def test_any_text_reads_back_the_same_and_passes(self):
        rng = random.Random(695)
        for _ in range(60):
            for path in (self.log, self.record):
                path.unlink(missing_ok=True)
            given = [any_entry(rng) for _ in range(rng.randrange(1, 8))]
            for entry in given:
                audit.append(self.root, entry)
            read = [{name: value for name, value in json.loads(line).items() if name not in ("n", "prev", "hash")} for line in self.log.read_text(encoding="utf-8").split("\n")[:-1]]
            self.assertEqual(read, given)
            self.assertEqual(audit.check(self.root), (len(given), []))

    def test_processes_that_write_at_once_lose_nothing_and_leave_a_whole_chain(self):
        rng = random.Random(695)
        code = "import sys; from pathlib import Path; from workshop.features import audit\nfor n in range(int(sys.argv[3])): audit.append(Path(sys.argv[1]), {'who': sys.argv[2], 'at': n, 'pad': 'x' * int(sys.argv[4])})"
        for _ in range(3):
            for path in (self.log, self.record):
                path.unlink(missing_ok=True)
            counts = [rng.randrange(5, 25) for _ in range(5)]
            writers = [subprocess.Popen([sys.executable, "-c", code, str(self.root), str(who), str(count), str(rng.randrange(90000))], cwd=Path(audit.__file__).parents[2]) for who, count in enumerate(counts)]
            self.assertEqual([one.wait() for one in writers], [0] * 5)
            found = [json.loads(line) for line in self.lines()]
            self.assertEqual([sum(e["who"] == str(who) for e in found) for who in range(5)], counts)
            self.assertTrue(all(after["prev"] == before["hash"] for before, after in zip(found, found[1:])))
            self.assertEqual(self.wrong(), [])

    def test_an_edit_to_any_one_line_names_that_line(self):
        self.fill()
        whole = self.lines()
        for at in range(5):
            for edit in (lambda line: line.replace(b'"step"', b'"stop"', 1), lambda line: line.replace(b": ", b":  ", 1), lambda line: b'{"type": "x", ' + line[1:], lambda line: b"\n"):
                self.log.write_bytes(b"".join([*whole[:at], edit(whole[at]), *whole[at + 1 :]]))
                self.assertEqual([one.split(" was")[0] for one in self.wrong()], [f"line {at + 1}"])

    def test_an_edited_line_with_its_hash_worked_out_again_fails_and_is_named(self):
        self.fill()
        whole = self.lines()
        for at in range(5):
            entry = {name: value for name, value in json.loads(whole[at]).items() if name != "hash"} | {"step": "forged"}
            self.log.write_bytes(b"".join([*whole[:at], audit._seal(entry)[0], *whole[at + 1 :]]))
            self.assertEqual([one.split(" was")[0] for one in self.wrong()], [f"line {at + 1}"])

    def test_a_line_taken_out_put_in_or_moved_fails(self):
        self.fill()
        whole = self.lines()
        for at in range(5):
            taken = [*whole[:at], *whole[at + 1 :]]
            for changed in (taken, [*whole[:at], whole[2], *whole[at:]], *([*taken[:to], whole[at], *taken[to:]] for to in range(5) if to != at)):
                self.log.write_bytes(b"".join(changed))
                self.assertTrue(self.wrong(), changed)

    def test_lines_cut_off_the_end_fail_and_a_later_entry_does_not_hide_it(self):
        self.fill()
        self.log.write_bytes(b"".join(self.lines()[:3]))
        self.assertIn("entries are missing after line 3", self.wrong()[0])
        self.fill(1)
        self.assertIn("line 4 is out of place", self.wrong()[0])

    def test_a_later_entry_does_not_hide_a_changed_last_line_or_a_lost_record(self):
        self.fill()
        entry = {name: value for name, value in json.loads(self.lines()[-1]).items() if name != "hash"} | {"step": "forged"}
        self.log.write_bytes(b"".join([*self.lines()[:-1], audit._seal(entry)[0]]))
        self.fill(1)
        self.assertIn("line 5 was changed", self.wrong()[0])
        self.log.unlink()
        self.record.unlink()
        self.fill()
        self.record.unlink()
        self.assertTrue(self.wrong())
        self.fill(1)
        self.assertTrue(self.wrong())

    def test_no_log_and_no_record_is_no_entries_and_a_record_alone_fails(self):
        self.assertEqual(audit.check(self.root), (0, []))
        self.fill(2)
        self.log.unlink()
        self.assertTrue(self.wrong())

    def test_a_half_written_last_line_fails_and_later_entries_still_check(self):
        self.fill(2)
        with self.log.open("ab") as log:
            log.write(b'{"type": "ste')
        self.assertEqual(self.wrong(), ["line 3 was changed, or was never written whole"])
        self.fill(2)
        self.assertEqual(len(self.lines()), 5)
        self.assertEqual(audit.check(self.root), (4, ["line 3 was changed, or was never written whole"]))

    def test_a_log_one_whole_entry_ahead_of_its_record_passes_and_goes_on(self):
        for before in (0, 3):
            for path in (self.log, self.record):
                path.unlink(missing_ok=True)
            self.fill(before)
            held = self.record.read_bytes() if before else b""
            self.fill(1)
            self.record.write_bytes(held) if held else self.record.unlink()
            self.assertEqual(audit.check(self.root), (before + 1, []))
            self.fill(1)
            self.assertEqual(audit.check(self.root), (before + 2, []))
            self.assertEqual(json.loads(self.record.read_text())["count"], before + 2)

    def test_a_record_that_cannot_be_written_takes_the_entry_back(self):
        self.fill(2)
        before = self.log.read_bytes()
        for _ in range(2):
            with mock.patch.object(audit, "write_json", side_effect=OSError("disk full")), self.assertRaisesRegex(ToolError, "disk full"):
                self.fill(1)
        self.assertEqual(self.log.read_bytes(), before)
        self.assertEqual(self.wrong(), [])

    def test_an_entry_reads_only_the_end_of_the_log(self):
        self.fill(1)
        with self.log.open("r+b") as log:
            log.write(b"\xff" * 10)  # an unread start can't stop a write
        for _ in range(3):
            audit.append(self.root, {"pad": "x" * audit.TAIL})
        reads = []
        real = audit._last_line
        with mock.patch.object(audit, "_last_line", side_effect=lambda log, size: reads.append(real(log, size)) or reads[-1]):
            self.fill(1)
        self.assertEqual(json.loads(reads[0])["n"], 4)
        self.assertEqual(len(self.wrong()), 1)


class Verify(Logs):
    def verify(self, *words):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = audit.command(SimpleNamespace(store=SimpleNamespace(root=self.root)), {}, ["audit", *(words or ["verify"])], None)
        return code, out.getvalue()

    def test_the_command_says_what_it_found_and_writes_nothing(self):
        self.assertEqual(self.verify(), (0, "The decision log has no entries.\n"))
        self.assertEqual(list(self.root.iterdir()), [])
        self.fill(3)
        before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in self.root.iterdir()}
        self.assertEqual(self.verify(), (0, "The decision log is whole. Entries: 3.\n"))
        self.assertEqual({path: (path.read_bytes(), path.stat().st_mtime_ns) for path in self.root.iterdir()}, before)
        self.log.write_bytes(self.log.read_bytes().replace(b"s1", b"s9"))
        code, said = self.verify()
        self.assertEqual(code, 1)
        self.assertIn("line 2 was changed", said)
        self.assertEqual(self.verify("clear")[0], 2)
        self.assertTrue(audit.COMMANDS["audit"].reads)


class Decisions(Case):
    def entries(self):
        path = self.engine.store.root / audit.LOG
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def said(self):
        return [(e["type"], e["step"], e["by"]) for e in self.entries() if "by" in e]

    def at_gate(self):
        run = self.start()
        run.pipeline["steps"].insert(1, {"id": "approve", "stage": "Build", "kind": "gate", "report": "tasks", "then": {"REJECTED": {"goto": "tasks", "max": 2}}})
        self.engine.save(run)
        return self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")

    def test_each_verdict_is_logged_once_and_the_events_keep_their_form(self):
        self.to_verify()
        self.assertEqual([(e["type"], e["step"], e["verdict"]) for e in self.entries()], [("step", "tasks", "READY"), ("step", "implement", ""), ("step", "qa", "SKIPPED")])
        self.assertFalse(any({"hash", "prev", "n"} & set(e) for e in self.engine.store.history()))
        self.assertEqual(audit.check(self.engine.store.root), (3, []))

    def test_other_verdicts_and_automatic_approvals_are_logged(self):
        run = self.start()
        self.engine.store.event(run, "independent_verdict", verdict="PASS", blocking=[], head="abc")
        self.engine.store.event(run, "auto_approved", source="docs", pr="https://example.test/1")
        self.engine.store.event(run, "resumed")
        self.assertEqual([(e["type"], e.get("by")) for e in self.entries()], [("independent_verdict", None), ("auto_approved", "workshop")])

    def test_a_yes_and_a_no_say_who_gave_them(self):
        for person, via, by in ((True, "board", "board"), (True, "", "terminal"), (False, "", "session")):
            for act, kind in ((lambda run: self.engine.approve(run), "approved"), (lambda run: self.engine.reject(run, "no"), "rejected"), (lambda run: self.engine.reject(run, "no", to="tasks"), "rejected")):
                self.setUp()
                run = self.at_gate()
                self.assertEqual((run.status, run.current["id"]), ("waiting", "approve"))
                self.engine.person, self.engine.via = person, via
                act(run)
                self.assertEqual(self.said(), [(kind, "approve", by)])

    def test_a_pass_is_logged_by_hand_or_by_a_comment(self):
        for comment, by in ((False, "session"), (True, "comment")):
            self.setUp()
            run = self.park_gone(self.start())
            self.engine._act(run, "pass", "") if comment else self.engine.accept(run)
            self.assertEqual(self.said(), [("passed", "tasks", by)])
            self.assertFalse(self.engine.comment)

    def test_a_yes_to_a_proposal_of_a_sweep_is_logged(self):
        run = self.at_gate()
        run.current["proposals"] = True
        with mock.patch.object(self.engine, "_proposals", return_value=[{"action": "skip"}] * 2), mock.patch.object(self.engine, "_question", return_value="Next?"):
            self.engine.approve(run)
        self.assertEqual(self.said(), [("approved", "approve", "session")])

    def test_where_the_log_cannot_be_written_no_answer_takes_effect(self):
        run = self.at_gate()
        (self.engine.store.root / audit.LOG).unlink()
        (self.engine.store.root / audit.LOG).mkdir()
        events, posts = self.engine.store.history(), list(self.source.reports)
        for act in (lambda run: self.engine.approve(run), lambda run: self.engine.reject(run, "no"), lambda run: self.engine.reject(run, "no", to="tasks")):
            with self.assertRaisesRegex(ToolError, "audit.jsonl can't be written"):
                act(self.engine.store.load("repo", "DE-1"))
            kept = Store(self.engine.store.root).load("repo", "DE-1")
            self.assertEqual((kept.status, kept.current["id"]), ("waiting", "approve"))
        self.assertEqual((self.engine.store.history(), self.source.reports), (events, posts))

    def test_a_go_on_a_merge_is_logged_before_it_merges(self):
        run, url = self.at_gate(), "https://github.com/o/r/pull/7"
        (self.engine.store.files(run) / "merges.md").write_text(url)
        with mock.patch.object(self.engine.store, "decided", side_effect=ToolError("full")), mock.patch.object(self.tools, "pr_state", create=True) as asked, self.assertRaises(ToolError):
            merging.merge_listed(self.engine, {"repos": {}}, run)
        asked.assert_not_called()
        self.engine.log_go(url)
        self.assertEqual([(*said, self.entries()[-1]["pr"]) for said in self.said()], [("approved", "merge", "session", url)])

    def test_a_push_waits_for_its_yes_to_be_logged(self):
        run = self.at_gate()
        run.current["kind"] = "ci"
        with mock.patch.object(self.engine.store, "decided", side_effect=ToolError("full")), mock.patch.object(self.engine, "_push_ci") as push, self.assertRaises(ToolError):
            self.engine.approve(run)
        push.assert_not_called()
