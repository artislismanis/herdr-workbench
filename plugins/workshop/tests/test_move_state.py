import isolation  # noqa: F401
import contextlib
import dataclasses
import errno
import fcntl
import importlib.util
import io
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workshop import events, store

SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"


def script(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


move_state = script("move_state")
IN_EVENTS = {kind: [*one.required, *one.optional, *one.retired] for kind, one in events.table().items()}
CAP = "implement still says FAILED after 2 rounds."


def run(key, status, **more):
    return {"format": 1, "repo": "shop", "key": key, "repo_path": "/src/shop", "base": "main", "pipeline": {"name": "ticket", "steps": [{"id": "implement", "kind": "agent"}]},
            "step": 0, "status": status, "reason": "", "reason_code": "", "your_turn": False} | more


def event(kind, **more):
    return {"at": "2026-12-01T10:00:00Z", "type": kind, "repo": "shop", "key": "K-1", **more}


class State(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp, self.count = Path(temp.name), 0
        self.bin, self.proc = self.temp / "bin", self.temp / "proc"
        self.bin.mkdir()
        self.process(1, "/sbin/init")
        for patch in (mock.patch.object(move_state, "PROC", self.proc), mock.patch.object(move_state, "locks", lambda: []), mock.patch.dict(os.environ, {"PATH": str(self.bin), "HOME": str(self.temp / "home")})):
            patch.start()
            self.addCleanup(patch.stop)
        self.fresh()

    def fresh(self):
        """An empty state folder, which the script then moves."""
        self.count += 1
        os.environ["XDG_STATE_HOME"] = str(self.temp / f"state{self.count}")
        self.root = self.temp / f"state{self.count}" / "workshop"
        (self.root / "runs").mkdir(parents=True)

    def process(self, pid, *words, cwd="/"):
        folder = self.proc / str(pid)
        folder.mkdir(parents=True)
        (folder / "cmdline").write_bytes("".join(f"{word}\0" for word in words).encode())
        (folder / "cwd").symlink_to(cwd)

    def systemctl(self, body):
        (self.bin / "systemctl").write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        (self.bin / "systemctl").chmod(0o755)

    def write(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if name.endswith(".jsonl") and isinstance(content, list):
            content = "".join(json.dumps(line) + "\n" for line in content)
        path.write_text(content if isinstance(content, str) else json.dumps(content, indent=2), encoding="utf-8")

    def at(self, name):
        return f"{self.root}/runs/shop--K-1/{name}"

    def read(self, name):
        text = (self.root / name).read_text(encoding="utf-8")
        return [json.loads(line) for line in text.splitlines()] if name.endswith(".jsonl") else json.loads(text)

    def tree(self, root=None):
        root = root or self.root
        return {str(path.relative_to(root)): path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file() and path.name != "lock"}

    def moved_tree(self):
        """The state without the backup and the time of the move."""
        return {name: data for name, data in self.tree().items() if not name.startswith(move_state.BACKUP) and name != move_state.MOVED}

    def main(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = move_state.main(list(args))
        return code, out.getvalue()

    def apply(self):
        code, out = self.main("--apply")
        self.assertEqual(code, 0, out)
        return out

    def refused(self, *said):
        """`--apply` refuses, says why, and changes nothing."""
        before = self.tree()
        code, out = self.main("--apply")
        self.assertEqual(code, 1, out)
        for one in said:
            self.assertIn(one, out)
        self.assertEqual(self.tree(), before)

    def backup(self):
        (found,) = self.root.glob(f"{move_state.BACKUP}*")
        return found

    def put_back(self):
        """The old folder, from the backup by its list."""
        listed = json.loads((self.backup() / move_state.LIST).read_text(encoding="utf-8"))["files"]
        found = self.moved_tree()
        for entry in listed:
            self.assertEqual(move_state.digest(found.pop(entry["new"])), entry["new_sha256"])
        for entry in listed:
            found[entry["old"]] = (self.backup() / entry["old"]).read_bytes()
            self.assertEqual(move_state.digest(found[entry["old"]]), entry["old_sha256"])
        return found

    def small(self):
        self.write("runs/shop--K-1.json", run("K-1", "running", sent_back="implement"))
        self.write("runs/shop--K-1/implement-1.md", f"See {self.at('brief.md')}\n")
        self.write("runs/shop--K-1/brief.md", "Do it.\n")
        self.write("events.jsonl", [event("parked", reason=CAP), event("step", step="implement", state="done")])


class Moves(State):
    def one_run(self, **more):
        self.write("runs/shop--K-1.json", run("K-1", **{"status": "running"} | more))
        self.apply()
        return self.read("runs/shop--K-1.json")

    def test_each_place_of_a_step_in_a_run_moves_and_a_name_beside_it_stays(self):
        steps = [{"id": "implement", "prompt": "implement.md", "park": "implement", "then": {"FAILED": {"goto": "implement", "max": 2, "prompt": "fix-qa.md"}}, "trial": {"again": "self-review.md"}},
                 {"id": "implementer", "report": "self-review", "output": "brief.md", "ask": "implement"}]
        found = self.one_run(
            pipeline={"name": "independent-review", "ticket_stage": "Plan", "steps": steps, "skips": ["draft-plan", "proof"]}, branch="implement", files_planned=["implement", "docs/implement.md"],
            loops={"implement": 1, "implement#": 2, "implementer": 3, "rework#": 4}, ruled={"implement:time limit": 1}, commands={"implement": "implement"},
            premises={"implement": [{"sender": "self-review qa", "premise": "implement"}]}, note={"step": "implement", "by": "self-review", "round": 1}, noted={"by": "qa", "text": "implement"},
            rungs={"implement": {"event": {"by": "self-review"}}}, last=["implement", "DONE"], ran=["tasks", "grill-plan"], next_prompt="implement.md",
            prompted_with=["fix-qa.md", "self-review", self.at("implement-2.md")], outcome_text="implement", guidance=[{"text": "implement"}])
        self.assertEqual(found["pipeline"], {"name": "second-ai-review", "work_item_stage": "Plan", "steps": [
            {"id": "build", "prompt": "build.md", "park": "implement", "then": {"FAILED": {"goto": "build", "max": 2, "prompt": "fix-qa.md"}}, "trial": {"again": "your-review.md"}},
            {"id": "implementer", "report": "your-review", "output": "work-item.md", "ask": "implement"}], "skips": ["write-work-item", "proof"]})
        self.assertEqual({key: found[key] for key in ("branch", "files_planned", "loops", "ruled", "commands", "premises", "note", "noted", "rungs", "last", "ran", "next_prompt", "prompted_with", "outcome_text", "guidance")}, {
            "branch": "implement", "files_planned": ["implement", "docs/implement.md"], "loops": {"build": 1, "build#": 2, "implementer": 3, "rework#": 4}, "ruled": {"build:time limit": 1},
            "commands": {"build": "implement"}, "premises": {"build": [{"sender": "your-review qa", "premise": "implement"}]}, "note": {"step": "build", "by": "your-review", "round": 1},
            "noted": {"by": "qa", "text": "implement"}, "rungs": {"build": {"event": {"by": "your-review"}}}, "last": ["build", "DONE"], "ran": ["tasks", "interview-work-item"], "next_prompt": "build.md",
            "prompted_with": ["fix-qa.md", "your-review", self.at("build-2.md")], "outcome_text": "implement", "guidance": [{"text": "implement"}]})

    def test_a_run_in_each_state_moves_with_its_code(self):
        cases = (
            ({"status": "running"}, ("working", "", "", "")),
            ({"status": "running", "held": "5h limit", "reason_code": "usage"}, ("working", "", "usage", "")),
            ({"status": "parked", "reason": "Broke.", "reason_code": "broken"}, ("held", "stop", "broken", "Broke.")),
            ({"status": "parked", "reason": "Broke."}, ("held", "stop", "unknown", "Broke.")),
            ({"status": "waiting", "reason": "Which?"}, ("held", "wait", "unknown", "Which?")),
            ({"status": "running", "your_turn": True}, ("held", "", "unknown", "")),
            ({"status": "done", "your_turn": True}, ("finished", "", "", "")),
        )
        for n, (old, _) in enumerate(cases):
            self.write(f"runs/shop--K-{n}.json", run(f"K-{n}", **old))
        self.apply()
        found = [self.read(f"runs/shop--K-{n}.json") for n in range(len(cases))]
        self.assertEqual([(one["state"], one.get("held_as", ""), one["reason_code"], one["reason"]) for one in found], [new for _, new in cases])
        self.assertEqual([one["your_turn"] for one in found], [False] * 5 + [True] * 2)
        self.assertEqual({one["format"] for one in found}, {3})
        self.assertFalse(any("status" in one for one in found))

    def test_the_text_of_a_stop_changes_only_the_step_it_starts_with(self):
        self.assertEqual(self.one_run(status="parked", reason=CAP + " Tell implement.")["reason"], "build still says FAILED after 2 rounds. Tell implement.")
        self.fresh()
        self.assertEqual(self.one_run(status="parked", reason="implementers say no")["reason"], "implementers say no")

    def test_each_shape_of_report_moves_with_the_paths_to_it(self):
        shapes = ("{}.md", "{}-2.md", "prompt-{}-1.md", "premise-{}-3.md", "held-{}.md", "stale-1.{}.md", "stale-12.{}-2.md", "stale-1.prompt-{}-1.md")
        stay = ("implement-notes.md", "implementer.md", "my-implement.md", "implement.md.bak", "implement.json", "tasks.md")
        names = {shape.format(old): shape.format(new) for shape in shapes for old, new in (("implement", "build"), ("brief", "work-item"))}
        elsewhere = "/src/shop/implement.md, implement.md and runs/shop--K-1/implement.md. implement, please"
        said = lambda files: "".join(f"Read `{self.at(one)}`.\n" for one in files) + elsewhere
        for name in (*names, *stay):
            self.write(f"runs/shop--K-1/{name}", said([*names, *stay]) if name.endswith(".md") else "{}")
        self.write("runs/shop--K-1/evals/implement.md", "deep\n")
        self.write("runs/shop--K-1.json", run("K-1", "running", hold_reason=said(names)))
        self.write("events.jsonl", [event("check_failed", reason=said(names))])
        self.apply()
        new = said([*names.values(), *stay])
        self.assertEqual({path.name for path in (self.root / "runs/shop--K-1").iterdir()}, {*names.values(), *stay, "evals"})
        for name in (*names.values(), "tasks.md", "implementer.md"):
            self.assertEqual((self.root / "runs/shop--K-1" / name).read_text(), new)
        self.assertTrue((self.root / "runs/shop--K-1/evals/implement.md").exists())
        self.assertEqual(self.read("runs/shop--K-1.json")["hold_reason"], said(names.values()))
        self.assertEqual(self.read("events.jsonl")[0]["reason"], said(names.values()))

    def test_a_report_keeps_its_time_and_mode_and_bytes_that_are_no_text(self):
        self.write("runs/shop--K-1.json", run("K-1", "running"))  # its format is that of the report
        self.write("runs/shop--K-1/implement.md", "")
        path = self.root / "runs/shop--K-1/implement.md"
        path.write_bytes(b"caf\xe9 " + self.at("brief.md").encode())
        path.chmod(0o640)
        os.utime(path, ns=(5, 1_700_000_000_123_456_789))
        self.apply()
        path = path.with_name("build.md")
        self.assertEqual(path.read_bytes(), b"caf\xe9 " + self.at("work-item.md").encode())
        self.assertEqual((path.stat().st_mode & 0o777, path.stat().st_mtime_ns), (0o640, 1_700_000_000_123_456_789))

    def test_each_event_moves_and_a_name_beside_it_stays(self):
        pairs = [
            (event("step", step="implement", state="running"), {"step": "build"}),
            (event("step", step="implementer", state="done"), {}),
            (event("passed", step="self-review", note="implement"), {"type": "overridden", "step": "your-review"}),
            (event("sent_back", step="implement", by="independent-review", verdict="FAILED"), {"type": "sent_to", "step": "build", "by": "check", "sender": "second-ai-review"}),
            (event("sent_back", step="implement", by="self-review", verdict="REJECTED"), {"type": "sent_to", "step": "build", "by": "unknown", "sender": "your-review"}),
            (event("sent_back", step="implement", by="note", verdict="REJECTED"), {"type": "sent_to", "step": "build", "by": "note", "sender": "note"}),
            (event("sent_to", step="implement", by="board", sender="self-review", verdict="REJECTED"), {"step": "build", "sender": "your-review"}),
            (event("merged", by="implement", approved=True), {}),
            (event("parked", reason=CAP, round_cap=True), {"type": "held", "reason": CAP.replace("implement", "build"), "reason_code": "unknown", "held_as": "stop"}),
            (event("waiting", reason="qa asks: implement?"), {"type": "held", "reason_code": "unknown", "held_as": "wait"}),
            (event("held", reason="", reason_code=""), {"held_as": "limit"}),
            (event("files_held", reason="x"), {}),
            (event("intervened", what="self-review", step="implement"), {"what": "your-review", "step": "build"}),
            (event("intervened", what="pass", step="qa"), {"what": "override"}),
            (event("intervened", what="override", step=""), {"what": "over-cap"}),
            (event("scored", what="pass"), {}),
            (event("send_back_cause", source="self-review", causes=["tests"]), {"source": "your-review"}),
            (event("scored", target="implement", label="implement"), {"target": "build"}),
            (event("independent_review", delivery="K-1", pr="u"), {"type": "second_ai_review"}),
            (event("independent_verdict", verdict="PASS"), {}),
            (event("dropped", reason="implement is not worth it"), {}),
            *((event("spent", step=old, usd=1.5), {"step": new}) for old, new in (("lead-chat", "principal"), ("workstream-lead", "lead"), ("lead", "operator"), ("lead-stops", "operator"), ("implement", "build"))),
            (event("later", step="lead"), {}),
        ]
        self.write("events.jsonl", [old for old, _ in pairs])
        self.apply()
        self.assertEqual(self.read("events.jsonl"), [old | new for old, new in pairs])

    def test_a_field_for_the_unit_of_work_moves_in_its_place_with_its_value(self):
        for changed in (True, False):
            self.fresh()
            found = self.one_run(brief_changed=changed, sent_back="implement", extra={"brief_changed": 1})
            self.assertEqual(list(found.items())[-3:], [("work_item_changed", changed), ("sent_back", "build"), ("extra", {"brief_changed": 1})])
        self.fresh()
        pairs = [(event("created", ticket="K-2", title="ticket"), event("created", work_item="K-2", title="ticket")), (event("left_alone", ticket="", why="ticket"), event("left_alone", work_item="", why="ticket")),
                 (event("follow_up_filed", ticket="K-3"), event("follow_up_filed", work_item="K-3")), (event("board_ask", tickets=2, waited=1.5), event("board_ask", work_items=2, waited=1.5)),
                 (event("finished", pipeline="ticket"), event("finished", pipeline="ticket"))]
        self.write("events.jsonl", [old for old, _ in pairs])
        self.apply()
        self.assertEqual([list(line.items()) for line in self.read("events.jsonl")], [list(new.items()) for _, new in pairs])

    def test_no_field_with_ticket_or_brief_in_its_name_is_left(self):
        old = lambda names: [name for name in names if "ticket" in name or "brief" in name]
        in_run = {"brief_changed", *old(field.name for field in dataclasses.fields(store.Run))}
        lines = [event(kind, **dict.fromkeys(old(names), "x")) for kind, names in IN_EVENTS.items() if old([kind, *names])]
        self.write("events.jsonl", [event("created", ticket="K-2"), event("board_ask", tickets=1), *lines])
        found = self.one_run(pipeline={"name": "ticket", "ticket_stage": "Plan", "steps": []}, **dict.fromkeys(in_run, True))
        self.assertEqual(old([*found, *found["pipeline"]]), [])
        self.assertEqual([left for line in self.read("events.jsonl") if (left := old([*line, line["type"]]))], [])

    def test_the_line_of_a_stop_with_no_code_moves_as_unknown_with_its_text(self):
        cases = [
            (event("parked", reason="Broke."), "unknown"),
            (event("waiting", reason="Which?", reason_code=""), "unknown"),
            (event("parked", reason="Broke.", reason_code=None), "unknown"),
            (event("parked", reason="Broke.", reason_code="broken"), "broken"),
            (event("waiting", reason="Which?", reason_code="question"), "question"),
            (event("held", reason="5h limit"), None),  # a limit is no stop
            (event("rejected", reason="No."), None),
        ]
        self.write("events.jsonl", [old for old, _ in cases])
        self.apply()
        found = self.read("events.jsonl")
        self.assertEqual([one.get("reason_code") for one in found], [code for _, code in cases])
        self.assertEqual([one["reason"] for one in found], [old["reason"] for old, _ in cases])

    def test_a_line_with_no_old_name_keeps_its_bytes(self):
        kept = '{"type":"rejected",  "note": "implement caf\u00e9", "n": 1.50}\n\n{"type": "ready"}'
        self.write("events.jsonl", [])
        (self.root / "events.jsonl").write_text(kept, encoding="utf-8")
        self.apply()
        self.assertEqual((self.root / "events.jsonl").read_text(encoding="utf-8"), kept)

    def test_the_names_come_from_the_tables(self):
        tables = self.temp / "tables"
        shutil.copytree(move_state.TABLES, tables)
        for table in tables.iterdir():
            table.write_text(re.sub(r'"(implement|brief)"', r'"old-\1"', table.read_text()).replace('"held"\n', '"halted"\n').replace('"held_as"', '"was"').replace('"build"', '"make"'))
        self.write("runs/shop--K-1.json", run("K-1", "parked", ran=["old-implement", "implement"]))
        self.write("runs/shop--K-1/old-brief.md", "")
        self.write("events.jsonl", [event("parked", reason="")])
        with mock.patch.object(move_state, "TABLES", tables):
            self.apply()
        found = self.read("runs/shop--K-1.json")
        self.assertEqual((found["state"], found["ran"]), ("halted", ["make", "implement"]))
        self.assertTrue((self.root / "runs/shop--K-1/work-item.md").exists())
        self.assertEqual(self.read("events.jsonl"), [event("halted", reason="", reason_code="unknown", was="stop")])

    def test_a_table_with_two_new_names_an_unknown_section_or_no_names_stops_it(self):
        self.small()
        for text, said in (('[saved.steps]\nimplement = "make"\n', "`implement` has two new names"), ("[saved.step]\na = 'b'\n", "`saved.step`"), ("[saved.steps]\na = 1\n", "`saved.steps`")):
            tables = self.temp / said.replace("`", "").replace(" ", "")
            shutil.copytree(move_state.TABLES, tables)
            (tables / "999.toml").write_text(text)
            with mock.patch.object(move_state, "TABLES", tables):
                self.refused(said)
        (self.temp / "none").mkdir()
        with mock.patch.object(move_state, "TABLES", self.temp / "none"):
            self.refused("no names for state")


class Writes(State):
    def test_with_no_flag_it_prints_each_change_and_writes_nothing(self):
        self.small()
        before = self.tree()
        code, out = self.main()
        self.assertEqual(code, 0)
        self.assertEqual(self.tree(), before)
        self.assertFalse((self.root / "lock").exists())
        for line in ('- status: "running"\n', '+ state: "working"\n', '+ sent_back: "build"\n', "runs/shop--K-1/implement-1.md -> runs/shop--K-1/build-1.md\n",
                     f"- See {self.at('brief.md')}\n+ See {self.at('work-item.md')}\n", 'events.jsonl:2\n- step: "implement"\n+ step: "build"\n', "Would change 4 files.\n"):
            self.assertIn(line, out)

    def test_the_backup_gives_the_old_folder_back_and_the_list_the_size_of_the_events(self):
        self.small()
        before = self.tree()
        self.assertIn(str(self.backup_after_apply()), self.main()[1])
        self.assertEqual(self.put_back(), before)
        self.assertEqual(json.loads((self.backup() / "list.json").read_text())["events_size"], (self.root / "events.jsonl").stat().st_size)
        self.assertEqual(self.backup().stat().st_mode & 0o777, 0o700)

    def test_the_list_has_the_size_of_events_that_dont_change(self):
        for lines in ([event("ready")], None):
            self.fresh()
            if lines:
                self.write("events.jsonl", lines)
            backup = self.backup_after_apply()
            self.assertEqual(json.loads((backup / "list.json").read_text())["events_size"], (self.root / "events.jsonl").stat().st_size if lines else 0)

    def backup_after_apply(self):
        self.apply()
        return self.backup()

    def test_a_second_apply_says_when_and_leaves_new_lines_and_a_running_board_alone(self):
        self.small()
        self.apply()
        with (self.root / "events.jsonl").open("a") as log:
            log.write(json.dumps(event("spent", step="lead")) + "\n")
        self.process(50, "python3", "-c", "code", "/x/plugins/workshop", "board")
        before = self.tree()
        with (self.root / "lock").open("a") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            self.assertRegex(self.apply(), r"^Moved at \d{4}-\d\d-\d\dT")
        self.assertEqual(self.tree(), before)

    def test_a_cut_off_apply_ends_as_one_whole_run_does_wherever_it_stops(self):
        self.small()
        real = {"replace": os.replace, "unlink": Path.unlink}

        def cut_at(stop):
            """Runs `--apply` until its nth write, and says how many it made."""
            made = []

            def through(call):
                def write(*args, **kwargs):
                    if len(made) == stop:
                        raise KeyboardInterrupt
                    made.append(call)
                    return real[call](*args, **kwargs)
                return write

            with mock.patch.object(os, "replace", through("replace")), mock.patch.object(Path, "unlink", through("unlink")):
                self.main("--apply")
            return made

        writes = cut_at(None)
        self.assertEqual(writes, ["replace"] * 6 + ["replace", "unlink"] * 2 + ["replace"] * 2)  # 4 copies, the list, the run, 2 renames, the events and the mark
        for stop in range(len(writes)):
            self.fresh()
            self.small()
            mine = self.tree()
            with self.assertRaises(KeyboardInterrupt):
                cut_at(stop)
            if stop <= 4:
                self.assertEqual(self.moved_tree(), mine, stop)
            else:
                self.assertIn("A move was cut off", self.main()[1])
            self.apply()
            whole = self.moved_tree()
            self.assertEqual(self.put_back(), mine, stop)
            self.assertEqual(sorted(whole), ["events.jsonl", "runs/shop--K-1.json", "runs/shop--K-1/build-1.md", "runs/shop--K-1/work-item.md"], stop)
            self.assertEqual(whole["runs/shop--K-1/build-1.md"].decode(), f"See {self.at('work-item.md')}\n", stop)
            self.assertEqual((self.read("runs/shop--K-1.json")["state"], self.read("events.jsonl")[0]["held_as"]), ("working", "stop"))

    def test_a_file_changed_after_a_cut_off_is_named_and_kept(self):
        self.small()
        with mock.patch.object(move_state, "finish", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.main("--apply")
        self.write("runs/shop--K-1/brief.md", "Changed.\n")
        code, out = self.main("--apply")
        self.assertEqual(code, 1)
        self.assertIn("runs/shop--K-1/brief.md: changed since the move began", out)
        self.assertEqual((self.root / "runs/shop--K-1/brief.md").read_text(), "Changed.\n")

    def test_a_damaged_copy_is_named_and_never_used(self):
        self.small()
        with mock.patch.object(move_state, "finish", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.main("--apply")
        (self.backup() / "runs/shop--K-1.json").write_text(json.dumps(run("K-1", "done")))
        before = self.tree()
        code, out = self.main("--apply")
        self.assertEqual(code, 1)
        self.assertIn("runs/shop--K-1.json: the copy or the tables changed since the move began", out)
        self.assertEqual(self.tree(), before)

    def test_a_file_changed_between_the_read_and_its_copy_stops_it(self):
        self.small()
        real = move_state.back_up

        def late(*args):
            self.write("runs/shop--K-1/brief.md", "Changed.\n")
            real(*args)

        with mock.patch.object(move_state, "back_up", late):
            code, out = self.main("--apply")
        self.assertEqual(code, 1)
        self.assertIn("runs/shop--K-1/brief.md: changed while the script ran\nNo old file has changed.", out)

    def test_a_disk_that_fills_up_during_the_copies_leaves_each_old_file(self):
        self.small()
        before = self.tree()
        with mock.patch.object(os, "fsync", side_effect=[None, OSError(errno.ENOSPC, "No space left on device")]):
            code, out = self.main("--apply")
        self.assertEqual(code, 1)
        self.assertRegex(out, r"before-move-\S+/runs/shop--K-1/\S+\.md: can't be written: No space left on device\nNo old file has changed\.")
        self.assertEqual(self.moved_tree(), before)
        self.apply()
        self.assertEqual(self.put_back(), before)

    def test_a_link_planted_at_a_spare_name_is_never_written_through(self):
        self.small()
        self.write("runs/shop--K-1/implement.md", "planted\n")
        config = self.temp / "config.toml"
        config.write_text("mine\n")
        config.chmod(0o640)
        for name in ("shop--K-1.json", "shop--K-1/build.md", "shop--K-1/work-item.md"):
            (self.root / "runs" / f"{name}{move_state.SPARE}").symlink_to(config)
        self.apply()
        self.assertEqual((config.read_text(), config.stat().st_mode & 0o777), ("mine\n", 0o640))
        self.assertEqual((self.root / "runs/shop--K-1/build.md").read_text(), "planted\n")
        self.assertEqual([path for path in self.root.rglob("*") if path.is_symlink() or path.name.endswith(move_state.SPARE)], [])

    def test_a_spare_file_is_closed_to_others_while_it_is_written(self):
        self.small()
        modes = []
        with mock.patch.object(os, "fsync", lambda file: modes.append(os.fstat(file).st_mode & 0o777)):
            self.apply()
        self.assertEqual(set(modes), {0o600})


class Refusals(State):
    def test_a_file_it_cant_read_is_named_and_nothing_is_written(self):
        for name, content, said in (
            ("runs/shop--K-2.json", "{", "runs/shop--K-2.json: can't be read"),
            ("runs/shop--K-2.json", "[]", "runs/shop--K-2.json: can't be read: it isn't a run"),
            ("runs/shop--K-2.json", run("K-2", "running", format=3), "runs/shop--K-2.json: can't be read: it has run format 3"),
            ("runs/shop--K-2.json", run("K-2", "running", format=True), "run format True"),
            ("runs/shop--K-2.json", run("K-2", "odd"), "it has the status 'odd'"),
            ("runs/shop--K-2.json", run("K-2", "running", state="x"), "two keys become one: status"),
            ("runs/shop--K-2.json", run("K-2", "running", loops={"grill-plan": 1, "interview-work-item": 2}), "two keys become one: grill-plan"),
            ("runs/shop--K-2.json", run("K-2", "running", brief_changed=True, work_item_changed=False), "two keys become one: brief_changed"),
            ("events.jsonl", json.dumps(event("created", ticket="K-2", work_item="K-3")), "line 1: two keys become one: ticket"),
            ("events.jsonl", '{"type": "ready"}\n{"type":\n', "events.jsonl: can't be read: line 2: "),
            ("events.jsonl", "[]\n", "events.jsonl: can't be read: line 1: it isn't an event"),
            ("events.jsonl", json.dumps(event("held", held_as="x")), "line 1: it has a `held_as` already"),
            ("events.jsonl", json.dumps(event("sent_back", step="implement", by="qa")), "line 1: it has no `verdict`"),
        ):
            self.fresh()
            self.small()
            (self.root / name).write_text(content if isinstance(content, str) else json.dumps(content))
            self.refused(said, "Nothing is written.")

    def test_a_link_or_a_closed_report_is_named(self):
        self.small()
        report = self.root / "runs/shop--K-1/tasks.md"
        (self.temp / "plain.md").write_text("x")
        for target in ("gone", "plain.md"):
            report.symlink_to(self.temp / target)
            self.refused("runs/shop--K-1/tasks.md: can't be read")
            report.unlink()
        self.write("runs/shop--K-1/tasks.md", "x")
        real = Path.read_bytes

        def closed(path):
            if path == report:
                raise PermissionError(errno.EACCES, "Permission denied")
            return real(path)

        with mock.patch.object(Path, "read_bytes", closed):
            code, out = self.main("--apply")
        self.assertEqual(code, 1)
        self.assertIn("runs/shop--K-1/tasks.md: can't be read: Permission denied\nNothing is written.", out)

    def test_a_new_name_that_is_taken_is_printed_with_the_old_one(self):
        self.small()
        self.write("runs/shop--K-1/build-1.md", "mine\n")
        self.refused("runs/shop--K-1/implement-1.md -> runs/shop--K-1/build-1.md: runs/shop--K-1/build-1.md is already there")

    def test_two_files_that_would_take_one_name_stop_it(self):
        tables = self.temp / "tables"
        shutil.copytree(move_state.TABLES, tables)
        (tables / "999.toml").write_text('[saved.files]\nnotes = "work-item"\n')
        self.small()
        self.write("runs/shop--K-1/notes.md", "")
        with mock.patch.object(move_state, "TABLES", tables):
            self.refused("runs/shop--K-1/work-item.md: two files take this name")

    def test_each_part_of_workshop_that_runs_is_named(self):
        self.small()
        self.write("runs/shop--K-2.json", run("K-2", "running", worktree="/trees/shop/k-2"))
        state = str(self.root)
        code = "import runpy; runpy.run_module('workshop')"
        for pid, said, words, cwd in (
            (20, "a tick", ("/usr/bin/python3", "-E", "-c", code, "/x/plugins/workshop", "tick"), "/"),
            (21, "the board", ("python3", "-m", "workshop", "board"), "/"),
            (22, "`workshop wait`", ("bash", "/x/bin/workshop", "wait"), "/"),
            (23, "the Lead", ("claude", "--settings", f"{state}/lead/.claude/settings.flag.json"), "/"),
            (24, "the Lead", ("claude", "--resume", "x"), f"{state}/lead"),
            (27, "the Lead", ("claude", "--name", "Lead"), "/"),
            (28, "the Lead", ("claude", "--name", "Principal"), "/"),
            (25, "an agent, shop--K-1", ("claude", "--add-dir", f"{state}/runs/shop--K-1", "--model", "opus"), "/"),
            (26, "an agent, /trees/shop/k-2/src", ("node", "/bin/claude", "--resume", "x"), "/trees/shop/k-2/src"),
        ):
            self.process(pid, *words, cwd=cwd)
            self.refused(f"  {said} (process {pid})")
            self.assertIn(said, self.main()[1])
        self.refused(*(f"(process {pid})" for pid in range(20, 28)))

    def test_what_is_no_part_of_workshop_never_stops_it(self):
        self.small()
        for pid, words, cwd in ((30, ("claude",), "/src/shop"), (31, ("vim", "/x/workshop", "notes"), "/"), (32, ("python3", "-m", "pytest", "plugins/workshop/tests"), "/"),
                                (33, ("python3", "sync.py", str(self.root)), "/"), (34, (), "/"), (os.getpid(), ("python3", "/x/plugins/workshop", "board"), "/")):
            self.process(pid, *words, cwd=cwd)
        (self.proc / "35").mkdir()  # it ended as the script looked
        self.apply()

    def test_no_process_list_stops_it(self):
        self.small()
        with mock.patch.object(move_state, "PROC", self.temp / "none"):
            self.refused("lists no process")

    def test_the_timer_and_a_systemctl_with_an_error_stop_it(self):
        self.small()
        for body, said in (("echo active", "the timer, workshop-tick.timer, is active"), ("echo activating; exit 3", "is activating"),
                           ("echo Failed to connect to bus >&2; exit 1", "can't say whether workshop-tick.timer runs: Failed to connect to bus"), ("exit 0", "no answer")):
            self.systemctl(body)
            self.refused(said)
        self.systemctl("echo inactive; exit 3")
        self.apply()

    def test_the_lock_is_held_to_the_last_write_and_one_in_other_hands_stops_it(self):
        self.small()
        (self.root / "lock").touch()
        with (self.root / "lock").open("a") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            self.refused("Another process has the lock")
        real, taken = os.replace, []

        def look(*args):
            with (self.root / "lock").open("a") as mine:
                try:
                    fcntl.flock(mine, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    taken.append(False)
                except BlockingIOError:
                    taken.append(True)
            real(*args)

        with mock.patch.object(os, "replace", look):
            self.apply()
        self.assertEqual(set(taken), {True})

    def test_no_state_folder_is_no_fault(self):
        shutil.rmtree(self.root)
        self.assertIn("No workshop state", self.apply())


class Named(State):
    def test_each_old_name_in_the_config_is_printed_and_no_config_file_changes(self):
        config = self.temp / "home/.config/workshop"
        files = {"config.toml": 'pause_new_at = 80\n# pause_steps_at = 1\nagent_token = "s3cret"\n[repos.shop]\npath = "/src/implementer"\n',
                 "pipelines/mine.toml": 'ticket_stage = "x"\nsteps = ["tasks", "implement"]\n[step.implement]\nask = "Shall we implement it?"\n', "prompts/implement.md": "implement\n"}
        for name, text in files.items():
            (config / name).parent.mkdir(parents=True, exist_ok=True)
            (config / name).write_text(text)
        self.small()
        said = [line for line in self.apply().splitlines() if line.startswith("Change by hand")]
        self.assertEqual(said, [f"Change by hand: {config}/{line}" for line in (
            "config.toml:1: `pause_new_at` becomes `hold_new_at`", "pipelines/mine.toml:1: `ticket_stage` becomes `work_item_stage`", "pipelines/mine.toml:2: `implement` becomes `build`",
            "pipelines/mine.toml:3: `implement` becomes `build`", "prompts/implement.md: its name becomes build.md")])
        self.assertEqual(self.tree(config), {name: text.encode() for name, text in files.items()})

    def test_each_other_state_file_with_an_old_name_is_printed_and_stays(self):
        self.small()
        others = {"audit.jsonl": [{"step": "implement"}], "filed.json": {"ticket": "K-2"}, "asks.json": {"loop": "implement#"}, "queue.json": {"file": self.at("brief.md")}, "runs/shop--K-1/x.json": {"by": "self-review"},
                  "sizes.json": {"x": "implementer", "note": "implement it"}}
        for name, content in others.items():
            self.write(name, content)
        before = self.tree()
        said = [line for line in self.apply().splitlines() if line.startswith("Left as it is")]
        self.assertEqual(said, [f"Left as it is: {name}: it holds an old name" for name in ("asks.json", "audit.jsonl", "filed.json", "queue.json", "runs/shop--K-1/x.json")])
        self.assertEqual({name: data for name, data in self.tree().items() if name in others}, {name: before[name] for name in others})

    def test_another_state_file_it_cant_read_is_named(self):
        self.small()
        self.write("runs/shop--K-1/ticket.json", {"by": "implement"})  # this one moves
        for name in ("other", "shut"):
            self.write(f"runs/shop--K-1/{name}.json", {"by": "implement"})
        closed, real = self.root / "runs/shop--K-1/shut.json", Path.read_text

        def read(path, *args, **kwargs):
            if path == closed:
                raise PermissionError(errno.EACCES, "Permission denied")
            return real(path, *args, **kwargs)

        with mock.patch.object(Path, "read_text", read):
            said = [line for line in self.main()[1].splitlines() if line.startswith("Left as it is")]
        self.assertEqual(said, ["Left as it is: runs/shop--K-1/other.json: it holds an old name",
                                "Left as it is: runs/shop--K-1/shut.json: can't be read, so it can hold an old name: Permission denied"])

    def test_a_control_in_text_of_other_people_never_reaches_the_terminal(self):
        code, shown = "\x1b[2K\r\x9b1m\u202e\x07", "<U+001B>[2K<U+000D><U+009B>1m<U+202E><U+0007>"
        self.small()
        self.write("runs/shop--K-1/tasks.md", f"caf\u00e9\t{code} {self.at('brief.md')}\n")
        self.write(f"runs/a{code}\nMoved 9 files/implement.md", "")
        self.write(f"runs/shop--K-1/{code}.json", {"step": "implement"})
        self.write("runs/shop--K-1.json", run("K-1", "running", ran=[{code: "implement"}]))
        self.process(40, "claude", "--add-dir", f"{self.root}/runs/{code}")
        for faulty in (False, True):
            if faulty:
                self.write(f"runs/{code}.json", "{")
            out = self.main()[1]
            self.assertEqual([c for c in out if c not in "\n\t" and not c.isprintable()], [])
            self.assertNotIn("\nMoved 9 files", out)
            for line in (f"- caf\u00e9\t{shown} {self.at('brief.md')}\n", f"runs/a{shown}<U+000A>Moved 9 files/implement.md -> ", f"an agent, {shown} (process 40)",
                         f"runs/{shown}.json: can't be read" if faulty else f"Left as it is: runs/shop--K-1/{shown}.json: it holds"):
                self.assertIn(line, out)


class Loads(State):
    def test_the_code_loads_a_run_in_each_state_with_every_field(self):
        more = {"loops": {"implement#": 1}, "brief_changed": True, "sent_back": "implement", "prompted_with": ["", "self-review", self.at("implement.md")], "held": "", "hold_reason": "", "landed": "", "outcome": ""}
        states = {"K-1": run("K-1", "running"), "K-2": run("K-2", "parked", reason=CAP), "K-3": run("K-3", "waiting", reason="Which?", reason_code="question"),
                  "K-4": run("K-4", "running", your_turn=True), "K-5": run("K-5", "done", landed="merged", outcome="merged")}
        for key, one in states.items():
            self.write(f"runs/shop--{key}.json", more | one)
        before = self.tree()
        self.apply()
        load = """
import json, sys
from dataclasses import fields
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from workshop import store
from workshop.store import Run, Store, run_from
store.FORMAT = 3  # as #1315 sets it
known = {field.name for field in fields(Run)} | {"format"}
for path in sorted(Path(sys.argv[2], "runs").glob("*.json")):
    saved, run = json.loads(path.read_text()), run_from(path.read_text(), path)
    print(json.dumps([sorted(set(saved) - known), run.state == saved["state"], saved["state"], run.stands, saved["reason_code"], run.your_turn, run.current["id"], run.work_item_changed]))
"""
        said = subprocess.run([sys.executable, "-B", "-c", load, str(Path(isolation.__file__).parents[1]), str(self.root)], capture_output=True, text=True)
        self.assertEqual(said.returncode, 0, said.stderr)
        self.assertEqual([json.loads(line) for line in said.stdout.splitlines()], [
            [[], True, "working", "working", "", False, "build", True], [[], True, "held", "stop", "unknown", False, "build", True], [[], True, "held", "wait", "question", False, "build", True],
            [[], True, "held", "working", "unknown", True, "build", True], [[], True, "finished", "finished", "", False, "build", True]])
        self.assertEqual(self.put_back(), before)


class Rules(State):
    """Each rule on inputs made from a fixed seed."""

    STEPS = ["implement", "self-review", "independent-review", "grill-plan", "draft-plan", "qa", "implementer", "lead", "lead-chat"]
    KINDS = ["parked", "waiting", "held", "passed", "sent_back", "rejected", "step", "spent", "independent_review", "ready"]

    def made(self, seed):
        self.fresh()
        self.random = random.Random(seed)
        pick = self.random.choice
        text = lambda: " ".join(pick([*self.STEPS, "parked", "caf\u00e9", CAP, self.at("brief.md"), self.at("implement-1.md"), "/src/implement.md"]) for _ in range(self.random.randint(0, 4)))
        some = lambda: self.random.sample(self.STEPS, 3)
        for n in range(3):
            self.write(f"runs/shop--K-{n}.json", run(f"K-{n}", pick(["running", "parked", "waiting", "done"]), reason=text(), your_turn=pick([True, False]), reason_code=pick(["", "gate"]),
                                                     ran=some(), loops={f"{one}{pick(['', '#'])}": 1 for one in some()}, extra={"x": [text()]}, last=[pick(self.STEPS), "DONE"]))
            for name in some():
                self.write(f"runs/shop--K-{n}/{pick(['', 'prompt-', 'stale-2.'])}{name}-{n}.md", text() + "\n")
        self.write("events.jsonl", [event(pick(self.KINDS), step=pick(self.STEPS), by=pick(self.STEPS), reason=text(), note=text(), verdict=pick(["FAILED", "REJECTED"])) for _ in range(12)])

    def test_a_second_apply_never_writes_anything(self):
        for seed in range(25):
            self.made(seed)
            self.apply()
            once = self.tree()
            self.apply()
            self.assertEqual(self.tree(), once, seed)

    def test_the_backup_always_gives_the_old_folder_back(self):
        for seed in range(25):
            self.made(seed)
            before = self.tree()
            self.apply()
            self.assertEqual(self.put_back(), before, seed)

    def test_no_field_of_a_run_and_no_event_is_ever_lost_or_moved(self):
        shape = lambda value: [shape(one) for one in (value.values() if isinstance(value, dict) else value)] if isinstance(value, (dict, list)) else type(value)
        kinds, marks = {"passed": "overridden", "sent_back": "sent_to", "independent_review": "second_ai_review"}, {"parked": "stop", "waiting": "wait", "held": "limit"}
        for seed in range(40):
            self.made(seed)
            runs, events, lines = [self.read(f"runs/shop--K-{n}.json") for n in range(3)], self.read("events.jsonl"), (self.root / "events.jsonl").read_text().splitlines()
            self.apply()
            for n, old in enumerate(runs):
                new = self.read(f"runs/shop--K-{n}.json")
                self.assertEqual(["state" if key == "status" else key for key in old] + ["held_as"] * (old["status"] in marks), list(new), seed)
                self.assertEqual(shape(old), shape({key: value for key, value in new.items() if key != "held_as"}), seed)
            after = self.read("events.jsonl")
            merged = {first: second for first, second, _ in json.loads((self.backup() / move_state.LIST).read_text())["merged"]}  # test_move_state_format_3.py has the rules of a pair
            events = [(n, one) for n, one in enumerate(events) if n not in merged.values()]
            self.assertEqual(len(after), len(events))
            for (n, old), new, line in zip(events, after, (self.root / "events.jsonl").read_text().splitlines()):
                if n in merged:
                    continue
                mark = marks.get(old["type"])
                self.assertEqual([*old, *(["reason_code"] if mark in ("stop", "wait") else []), *(["held_as"] if mark else []), *(["sender"] if old["type"] == "sent_back" else [])], list(new), seed)
                self.assertEqual((new["type"], new.get("held_as")), ("held" if mark else kinds.get(old["type"], old["type"]), mark), seed)
                if new == old:
                    self.assertIn(line, lines)


if __name__ == "__main__":
    unittest.main()
