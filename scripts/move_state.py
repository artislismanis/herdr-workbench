#!/usr/bin/env python3
"""Moves the saved files to format 3, by the `saved` tables in rename/ and the rows in saved_names.py. docs/reference/run-files.md says when to run it.

Usage: move_state.py [--undo BACKUP] [--apply]

With no --apply it prints each change and writes nothing. With --undo it puts the backup of the last move back.
"""

import argparse
import contextlib
import fcntl
import functools
import hashlib
import itertools
import json
import os
import re
import runpy
import shutil
import subprocess
import sys
import time
import tomllib
from bisect import bisect_left
from collections import Counter
from fnmatch import fnmatchcase
from pathlib import Path, PurePath

TABLES = Path(__file__).resolve().parent / "rename"
CHECKOUT, CODE = TABLES.parents[1], "plugins/workshop/workshop"
SECTIONS = ("state", "states", "your_turn", "events", "marks", "added", "steps", "files", "fields", "run_fields", "event_fields", "acts", "roles", "config",
            "config_values", "config_files", "format_3_files")
PROC = Path("/proc")
TIMERS = ("workshop-tick.timer", "workshop-sample.timer")
OLD_FORMAT, MID_FORMAT, NEW_FORMAT = 1, 2, 3
RUNS = "runs/*.json"
STATES = ("sizes.json", "follow-ups.json", "leftovers.json", "landed.json", "runs/*/old-faults.json", "workstreams/*/record.json", "workstreams/reconcile.json")
EVENTS, LIST, MOVED, BACKUP, SPARE = "events.jsonl", "list.json", "moved.json", "before-move-", ".move-tmp"
OTEL, PLACES = "otel.json", ("start", "live", "past")
WAITS = "wait-*.json"  # each has a count of the events that a wait of a lead has read
UNDO, UNDONE, AFTER, NEW_LINES = "undo.json", "undone.json", "after-move-", "new-events.jsonl"
UNWRITTEN = "Nothing is written."

# Where a run file holds the id of a step. Any other text in it stays, apart from a path to a renamed file.
BY_STEP = ("commands", "arms", "model_refused", "off_trial", "rungs", "denied_step", "reads", "seen_by", "passed", "loops", "send_backs",
           "premises", "diagnosis", "ruled", "note", "noted")
OF_STEPS = ("next_prompt", "prompted_with", "premise_round", "sent_back", "senders", "last", "ran", "reworking", "told", "unvetted", "cut_step", "rules_from")
IN_PIPELINE = ("id", "name", "steps", "skips", "goto", "last", "report", "prompt", "again", "output")
SENT_BY = ("step", "by", "sender")
IN_EVENT = ("target", "source", "pipeline")
WITH_STEP = ("step", "by", "sender", "what")  # only in an event with a `step`, as `by` can name a person
AGENT_PATH = re.compile(r"/workshop/(runs|agent-settings|lead)/([^/]+)")


class Fault(Exception):
    """Why the script stops, in words for the person. Each argument is one line."""


def said(error):
    return error.args if isinstance(error, Fault) else (str(error),)


def say(*lines):
    """Prints each line. A character that doesn't print shows as a code such as <U+001B>. Reports and file names hold text that other people wrote."""
    print(*("".join(c if c == "\t" or c.isprintable() else f"<U+{ord(c):04X}>" for c in line) for line in lines), sep="\n")


def load(folder):
    tables = {section: {} for section in SECTIONS}
    for path in sorted(folder.glob("*.toml")):
        for section, entries in tomllib.loads(path.read_text(encoding="utf-8")).get("saved", {}).items():
            if section not in tables or not isinstance(entries, dict) or not all(isinstance(new, str) for new in entries.values()):
                raise Fault(f"{path.name}: unknown section or wrong value at `saved.{section}`")
            for old, new in entries.items():
                if tables[section].setdefault(old, new) != new:
                    raise Fault(f"{path.name}: `{old}` has two new names in `saved.{section}`")
    if empty := [section for section in SECTIONS if not tables[section]]:
        raise Fault(f"{folder}: no names for {', '.join(empty)}")
    return tables


def either(words):
    return "|".join(map(re.escape, sorted(words, key=len, reverse=True)))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def leaves(value, change):
    """The same value with each text in it changed."""
    if isinstance(value, dict):
        return {key: leaves(item, change) for key, item in value.items()}
    if isinstance(value, list):
        return [leaves(item, change) for item in value]
    return change(value) if isinstance(value, str) else value


def rekeyed(found, name):
    """The same dict with each key renamed, in its old place."""
    new = {name(key): value for key, value in found.items()}
    if len(new) != len(found):
        taken = Counter(map(name, found))
        raise Fault(f"two keys become one: {', '.join(key for key in found if name(key) != key and taken[name(key)] > 1)}")
    return new


def same(name, pattern):
    """Whether a path fits a pattern. The `*` of a plain match takes in a `/` too, so `runs/*.json` would fit a file in the folder of a run."""
    return name.count("/") == pattern.count("/") and fnmatchcase(name, pattern)


def shipped():
    """What saved_names.py holds: the rows, and how it reads them."""
    path = CHECKOUT / CODE / "saved_names.py"
    if not path.is_file():
        raise Fault(f"{path}: it isn't there, and it holds the names for format 3. Get it with the script", UNWRITTEN)
    return runpy.run_path(str(path))


def renamed(node, found):
    """As `_mapped` in saved_names.py on a read, but two keys that would become one stop it."""
    if node is None:
        return found
    if isinstance(found, dict):
        return rekeyed({key: renamed(node.below.get(key, node.below.get("*")), value) for key, value in found.items()}, lambda key: node.keys[0].get(key, key))
    if isinstance(found, list):
        return [renamed(node.below.get("*"), value) for value in found]
    return node.values[0].get(found, found) if isinstance(found, str) else found


def survivors(count, merged):
    """The old number of each line that is left once these pairs are merged. A pair is [first line, second line, the one whose place it takes]."""
    gone = {first + second - at for first, second, at in merged}
    return [number for number in range(count) if number not in gone]


def forward(count, merged):
    """From a count of lines in the old log to that in the new one. A place between the two lines of a pair goes ahead of the merged line."""
    left = survivors(count, merged)
    return lambda lines: bisect_left(left, lines) - any(at == first < lines <= second for first, second, at in merged)


def backward(count, merged):
    """From a count of lines in the new log to that in the old one."""
    left, sent = survivors(count, merged), {second for first, second, at in merged if at == first}

    def turn(lines):
        old = 0 if not lines else count if lines > len(left) else left[lines - 1] + 1
        while old in sent and lines:  # its merged line is before this place
            old += 1
        return old
    return turn


class Names:
    """How saved content moves. It writes no file."""

    def __init__(self, root, tables):
        self.tables, self.steps, self.saved = tables, tables["steps"], shipped()
        self.others = tables["format_3_files"]
        stems = self.stems = self.steps | tables["files"]
        shape = rf"((?:stale-\d+\.)?(?:prompt-|premise-|held-)?)({either(stems)})((?:-(?:\d+|\*))?\.md)"
        self.file = re.compile(shape)
        self.start = re.compile(rf"({either(self.steps)})(?![\w-])")
        roots = {str(root), str(root.resolve())}
        roots |= {f"~/{PurePath(one).relative_to(Path.home())}" for one in roots if PurePath(one).is_relative_to(Path.home())}
        self.path = re.compile(rf"((?:{either(roots)})/runs/[^/\n]+/){shape}(?![\w-]|\.\w)")
        self.other = re.compile(rf"((?:{either(roots)})/runs/[^/\n]+/)({either(self.others)})(?![\w-]|\.\w)")

    def node(self, name):
        """What the rows say of this file."""
        return self.saved["_tree"](tuple(row for row in self.saved["ROWS"] if same(name, row.file)), name)

    def paths(self, text):
        return self.path.sub(lambda found: found[1] + found[2] + self.stems[found[3]] + found[4], text)

    def file_name(self, name):
        found = self.file.fullmatch(name)
        return found[1] + self.stems[found[2]] + found[3] if found else name

    def to(self, name, number):
        """The new path of a file whose content has this format."""
        path = PurePath(name)
        new = self.file_name(path.name) if number == OLD_FORMAT else path.name
        return str(path.with_name(self.others.get(new, new) if same(name, "runs/*/*") else new))

    def name(self, text):
        """The new name for a text that is a whole step id, file name or path."""
        return self.steps.get(text) or self.paths(self.file_name(text))

    def leading(self, text):
        """As `name`, for a text that only starts with the id of a step, such as `<step>#`."""
        return self.start.sub(lambda found: self.steps[found[1]], text, count=1) if self.start.match(text) else text

    def by_step(self, value):
        if isinstance(value, list):
            return [self.by_step(item) for item in value]
        if not isinstance(value, dict):
            return leaves(value, self.paths)
        return rekeyed({key: " ".join(map(self.name, item.split(" "))) if key in SENT_BY and isinstance(item, str) else self.by_step(item)
                        for key, item in value.items()}, self.leading)

    def pipeline(self, value, key=""):
        if isinstance(value, dict):
            return rekeyed({one: self.pipeline(item, one) for one, item in value.items()}, lambda one: self.tables["fields"].get(one, one))
        if isinstance(value, list):
            return [self.pipeline(item, key) for item in value]
        return leaves(value, self.name if key in IN_PIPELINE else self.paths)

    def run(self, old):
        (field,), fields = self.tables["state"], self.tables["state"] | self.tables["run_fields"]
        new = {"format": MID_FORMAT}
        for key, value in old.items():
            if key == "pipeline":
                new[key] = self.pipeline(value)
            elif key in BY_STEP:
                new[key] = self.by_step(value)
            elif key == "reason" and isinstance(value, str) and old.get(field) in self.tables["marks"]:  # a person typed the reason of a drop, so its first word stays
                new[key] = self.paths(self.leading(value))
            elif key != "format":
                new[key] = leaves(value, self.name if key in OF_STEPS else self.paths)
        if field in old:
            was, turn = old[field], self.tables["your_turn"] if old.get("your_turn") else {}
            if was not in self.tables["states"]:
                raise Fault(f"it has the {field} {was!r}, which the tables don't name")
            new[field] = turn.get(was) or self.tables["states"][was]
            if (was in turn or was in self.tables["marks"]) and not new.get("reason_code"):
                new["reason_code"] = self.tables["added"]["no_code"]
            if was in self.tables["marks"]:
                new[self.tables["added"]["mark"]] = self.tables["marks"][was]
        return rekeyed(new, lambda key: fields.get(key, key))

    def event(self, old):
        kind, new = old.get("type"), {}
        for key, value in old.items():
            if key == "type":
                new[key] = self.tables["events"].get(value, value)
            elif key == "step" and kind == "spent" and value in self.tables["roles"]:
                new[key] = self.tables["roles"][value]
            elif key == "what" and kind == "intervened" and value in self.tables["acts"]:
                new[key] = self.tables["acts"][value]
            elif isinstance(value, str) and (key in IN_EVENT or key in WITH_STEP and "step" in old):
                new[key] = self.steps.get(value, value)
            elif key == "reason" and kind in self.tables["marks"] and isinstance(value, str):
                new[key] = self.paths(self.leading(value))
            else:
                new[key] = leaves(value, self.paths)
        if kind == "sent_back":
            if missing := [key for key in ("step", "by", "verdict") if key not in old]:
                raise Fault(f"it has no `{missing[0]}`")
            new["sender"] = new["by"]
            if old["by"] != "note":
                new["by"] = self.tables["added"]["by_person" if old["verdict"] == "REJECTED" else "by_verdict"]
        if kind in self.tables["marks"]:
            if kind in self.tables["states"] and not old.get("reason_code"):  # an old `held` event is a limit, so it's no stop
                new["reason_code"] = self.tables["added"]["no_code"]
            if (mark := self.tables["added"]["mark"]) in old:
                raise Fault(f"it has a `{mark}` already")
            new[mark] = self.tables["marks"][kind]
        return rekeyed(new, lambda key: self.tables["event_fields"].get(key, key))

    def parsed(self, lines, number):
        """Each line as saved, and as format 2 has it, by its place in the log."""
        found = {}
        for at, line in enumerate(lines):
            if line.strip():
                try:
                    if not isinstance(old := json.loads(line), dict):
                        raise Fault("it isn't an event")
                    found[at] = old, self.event(old) if number == OLD_FORMAT else old
                except (TypeError, ValueError, Fault) as error:
                    raise Fault(f"line {at + 1}: {error}") from error
        return found

    def pairs(self, data, number, places):
        """Each `rejected` line that its `sent_to` follows: docs/reference/run-files.md, Two lines for one no in a move."""
        found, before = [], {}
        for at, (_, event) in self.parsed(data.split(b"\n"), number).items():
            whose = str((event.get("repo"), event.get("key")))
            if before.get(whose, ("", 0))[0] == "rejected" and (event.get("type"), event.get("verdict")) == ("sent_to", "REJECTED"):
                first = before[whose][1]
                found.append([first, at, at if any(first + 1 < place <= at for place in places) else first])
            before[whose] = event.get("type"), at
        return found

    def events(self, data, number, merged):
        lines, node = data.split(b"\n"), self.node(EVENTS)
        found = self.parsed(lines, number)
        for first, second, at in merged:
            no, sent = found[first][1], found[second][1]
            more = {"note": no["note"]} if "note" in no and not sent.get("note") else {}
            if no.get("by") and not sent.get("who"):
                more["who"] = no["by"]
            found[at] = None, sent | more
        for at, (old, event) in found.items():
            try:
                new = renamed(node, event)
            except Fault as error:
                raise Fault(f"line {at + 1}: {error}") from error
            if new != old:
                lines[at] = json.dumps(new).encode()
        return b"\n".join(lines[at] for at in survivors(len(lines), merged))

    def moved(self, name, data, number, merged=()):
        """The new content of the file with this path in the state folder, from content in this format."""
        try:
            if name == EVENTS:
                return self.events(data, number, merged)
            if name.endswith(".json"):
                old = new = json.loads(data)
                if same(name, RUNS):
                    new = (self.run(old) if run_format(old) == OLD_FORMAT else old) | {"format": NEW_FORMAT}
                new = renamed(self.node(name), new) if isinstance(new, (dict, list)) else new
                return data if new == old else json.dumps(new, indent=2).encode()
            text = data.decode("utf-8", "surrogateescape")
            text = self.other.sub(lambda found: found[1] + self.others[found[2]], self.paths(text) if number == OLD_FORMAT else text)
            return text.encode("utf-8", "surrogateescape")
        except (TypeError, ValueError, RecursionError, Fault) as error:
            raise Fault(f"{name}: can't be read: {error}") from error

    def log_format(self, data):
        """The format of a log with no run file to tell it. Only format 1 has these types and fields."""
        for line in data.split(b"\n"):
            with contextlib.suppress(ValueError, RecursionError):  # `parsed` names a line it can't read
                if isinstance(event := json.loads(line), dict) and (event.keys() & self.tables["event_fields"].keys() or str(event.get("type")) in self.tables["events"]):
                    return OLD_FORMAT
        return MID_FORMAT


def run_format(run):
    if not isinstance(run, dict):
        raise Fault("it isn't a run")
    if type(known := run.get("format", OLD_FORMAT)) is not int or known not in (OLD_FORMAT, MID_FORMAT):
        raise Fault(f"it has run format {known!r}, which this script doesn't know")
    return known


def saved(root):
    """Each run, report and log. A run file goes first, as its new format stops an older workshop from running on a part of the move."""
    runs = root / "runs"
    reports = [path for folder in sorted(runs.glob("*")) if folder.is_dir() for path in sorted(folder.glob("*.md"))]
    return [*sorted(runs.glob("*.json")), *reports, *([root / EVENTS] if (root / EVENTS).exists() else [])]


def matching(root, patterns):
    return [path for pattern in patterns for path in sorted(root.glob(pattern))]


def plain(root, name):
    """What the file holds, or None where there is none. A link on the way to it stops the script, as it leads elsewhere."""
    path = root / name
    folders = [root / parent for parent in PurePath(name).parents if parent.name]
    if any(one.is_symlink() for one in (path, *folders)):
        raise Fault(f"{name}: can't be read: it or its folder is a link")
    if any(one.exists() and not one.is_dir() for one in folders) or path.exists() and not path.is_file():
        raise Fault(f"{name}: can't be read: it's no plain file, or its folder is no folder")
    try:
        return path.read_bytes() if path.exists() else None
    except OSError as error:
        raise Fault(f"{name}: can't be read: {error.strerror}") from error


def line_ends(data):
    """The start of the log and the end of each line. A last line with no end counts as a line."""
    return [0, *(line.end() for line in re.finditer(rb"[^\n]*\n|[^\n]+\Z", data))]


def is_sound(state):
    """As `_shaped` in otel.py, which this can't import, as the swap renames that code."""
    if not (isinstance(state, dict) and isinstance(state.get("id"), str) and isinstance(state.get("behind", {}), dict)):
        return False
    numbers = [state.get(name) for name in PLACES] + [state.get(name, 0) for name in ("rejected", "too_old")]
    return all(type(one) is int and one >= 0 for one in numbers)


def sends(data):
    """The state in `otel.json`, or None where it's damaged or not there."""
    try:
        state = json.loads(data or b"")
    except (ValueError, RecursionError):
        return None
    return state if is_sound(state) else None


def shifted(data, was, now, turn=lambda lines: lines):
    """The content of `otel.json` for the log `now`. `turn` gives the lines before a place there, from those before it in the log `was`."""
    if not data.strip():
        return data
    if not (state := sends(data)):
        say(f"Left as it is: {OTEL}: it's damaged, so workshop sends nothing from it")
        return data
    lines, ends = {end: number for number, end in enumerate(line_ends(was))}, line_ends(now)
    if wrong := [name for name in PLACES if state[name] not in lines]:
        raise Fault(f"{OTEL}: `{wrong[0]}` is {state[wrong[0]]}, which is inside a line of {EVENTS} or past its end. Put the old lines of {EVENTS} back ahead of the new ones.",
                    f"Or delete {OTEL} to send again from the end of {EVENTS}, and lose the events not sent yet. Don't run `workshop send-past` after that, as it can send events twice.")
    new = state | {name: ends[min(turn(lines[state[name]]), len(ends) - 1)] for name in PLACES}
    return data if new == state else json.dumps(new, indent=2).encode()


def reads(data):
    """The state in a `wait-*.json`, or None where it has no count of the events read."""
    try:
        state = json.loads(data)
    except (ValueError, RecursionError):
        return None
    return state if isinstance(state, dict) and type(state.get("read")) is int and state["read"] >= 0 else None


def recounted(data, log, merged, is_undo=False):
    """The content of a `wait-*.json` once these pairs of the old `log` are merged, or taken apart again. As `Log.read` in store.py, it counts no blank line."""
    if not (state := reads(data)):
        return data
    read, left = state["read"], set(survivors(log.count(b"\n") + 1, merged))
    lines = [at for at, line in enumerate(log.split(b"\n")) if line.strip()]
    if is_undo:
        olds = [number for number, at in enumerate(lines, 1) if at in left]  # the old count for each new one
        new = len(lines) if read >= len(olds) else olds[read - 1] if read else 0
    else:
        new = read - sum(at not in left for at in lines[:read])
    return data if new == read else json.dumps(state | {"read": new}, indent=2).encode()


def values(value, at=""):
    if isinstance(value, (dict, list)) and value:
        for key, item in value.items() if isinstance(value, dict) else enumerate(value):
            yield from values(item, f"{at}.{key}" if at else str(key))
    else:
        yield f"{at}: {json.dumps(value)}"


def differences(name, old, new, merged=()):
    """The lines that differ, or for JSON the fields. The line that a merged pair loses has no new one."""
    news, gone = iter(new.split(b"\n")), {first + second - at for first, second, at in merged}
    pairs = ((at + 1, (line, b"" if at in gone else next(news))) for at, line in enumerate(old.split(b"\n"))) if not name.endswith(".json") else [(0, (old, new))]
    for number, (was, now) in pairs:
        if was != now:
            say(f"{name}:{number}" if number else name)
            before, after = ([line.decode("utf-8", "replace")] if name.endswith(".md") else list(values(json.loads(line))) if line else [] for line in (was, now))
            held, holds = set(before), set(after)
            say(*(f"- {line}" for line in before if line not in holds), *(f"+ {line}" for line in after if line not in held))


def listed(name, to, old, new, number=NEW_FORMAT):
    return {"old": name, "new": to, "old_sha256": digest(old), "new_sha256": digest(new), "new_size": len(new), "format": number}


def changes(entry):
    return entry["old"] != entry["new"] or entry["old_sha256"] != entry["new_sha256"]


def formats(root, names):
    """The format of each run file it can read, and that of the log and of any file with no run."""
    found = {}
    for path in (root / "runs").glob("*.json"):
        with contextlib.suppress(OSError, ValueError, RecursionError, Fault):  # the plan stops on it, and names it
            found[path.stem] = run_format(json.loads(path.read_bytes()))
    if (root / MOVED).exists():
        return found, MID_FORMAT
    if len(known := set(found.values())) > 1:
        raise Fault(f"Some run files have format 1 and some format 2, and there is no {MOVED} to say which the log has.",
                    *(f"  runs/{name}.json has format {number}" for name, number in sorted(found.items())), UNWRITTEN)
    return found, known.pop() if known else names.log_format(plain(root, EVENTS) or b"")


def plan(root, names):
    """What to move, printed as it's found. Nothing is written, and one file it can't move stops it all."""
    entries, faults, log, merged, sent = [], [], (b"", b""), [], None
    runs, start = formats(root, names)
    try:
        sent = plain(root, OTEL)
    except Fault as fault:
        faults += fault.args
    for path in sorted([*saved(root), *matching(root, [*(f"runs/*/{old}" for old in names.others), *STATES])], key=lambda path: path.name == EVENTS):
        name = str(path.relative_to(root))
        number = runs.get(PurePath(name).parts[1].removesuffix(".json"), start) if name.startswith("runs/") else start
        try:
            old = plain(root, name)
            if name == EVENTS:
                state, ends = sends(sent), line_ends(old)
                merged = names.pairs(old, number, [bisect_left(ends, state[place]) for place in PLACES] if state else [])
            new = names.moved(name, old, number, merged)
        except Fault as fault:
            faults.append(str(fault) if str(fault).startswith(name) else f"{name}: can't be read: {fault}")
            continue
        to = names.to(name, number)
        if to != name and os.path.lexists(root / to):
            faults.append(f"{name} -> {to}: {to} is already there")
        if name == EVENTS:
            log = old, new
        if to != name or new != old or not name.endswith(".md"):  # an undo needs a copy of each file the new code writes to, changed or not
            entries.append(listed(name, to, old, new, number))
            differences(name, old, new, merged)
            if to != name:
                say(f"{name} -> {to}")
    try:
        if not faults and sent is not None and (new := shifted(sent, *log, forward(len(line_ends(log[0])) - 1, merged))) != sent:
            entries.append(listed(OTEL, OTEL, sent, new))
            differences(OTEL, sent, new)
    except Fault as fault:
        faults += fault.args
    for path in matching(root, [WAITS]):
        try:
            old = plain(root, path.name)
        except Fault as fault:
            faults += fault.args
            continue
        if reads(old) is None:
            say(f"Left as it is: {path.name}: it has no count of the events read")
            continue
        entries.append(listed(path.name, path.name, old, new := recounted(old, log[0], merged)))
        differences(path.name, old, new)
    faults += [f"{to}: two files take this name" for to, count in Counter(entry["new"] for entry in entries).items() if count > 1]
    if faults:
        raise Fault(*faults, UNWRITTEN)
    return {"format": NEW_FORMAT, "from": start, "merged": merged, "others": [*names.others.values()], "files": entries}


def running(root):
    """What of workshop runs on this machine, by name, or why that can't be told."""
    found = []
    for timer in TIMERS if shutil.which("systemctl") else ():  # with none, no timer can run
        try:
            asked = subprocess.run(["systemctl", "--user", "is-active", timer], capture_output=True, text=True, timeout=30)
            state, error = asked.stdout.strip(), asked.stderr.strip()
        except (OSError, subprocess.TimeoutExpired) as failed:
            state, error = "", str(failed)
        if state not in ("inactive", "failed", "unknown"):  # `unknown` is a timer this machine never had
            found.append(f"the timer, {timer}, is {state}" if state else f"systemctl can't say whether {timer} runs: {error or 'no answer'}")
    pids = sorted(int(folder.name) for folder in PROC.glob("[0-9]*"))
    if not pids:
        found.append(f"{PROC} lists no process, so nothing says what runs")
    trees = worktrees(root)
    for pid in pids:
        if pid == os.getpid():
            continue
        try:
            words = (PROC / str(pid) / "cmdline").read_bytes().decode("utf-8", "replace").rstrip("\0").split("\0")
        except (FileNotFoundError, ProcessLookupError):  # it has ended
            continue
        try:
            cwd = os.readlink(PROC / str(pid) / "cwd")
        except OSError:  # it has ended, or it's another user's
            cwd = ""
        if what := part_of(words, cwd, root, trees):
            found.append(f"{what} (process {pid})")
    return found


def worktrees(root):
    found = set()
    for path in (root / "runs").glob("*.json"):
        try:
            found |= {tree for tree in re.findall(r'"worktree": "([^"]+)"', path.read_text(encoding="utf-8", errors="replace"))}
        except OSError:  # the plan stops on it, and names it
            continue
    return found


def part_of(words, cwd, root, trees):
    """What part of workshop a process is, or nothing."""
    programs = [PurePath(word).name for word in words[:4]]  # past an interpreter, or `timeout` and its limit
    if "claude" in programs:
        inside = lambda folder: bool(cwd) and PurePath(cwd).is_relative_to(folder)
        at = next((found for word in words if (found := AGENT_PATH.search(word))), None)
        if inside(root / "lead") or at and at[1] == "lead" or {"Lead", "Principal"} & {after for flag, after in zip(words, words[1:]) if flag == "--name"}:
            return "the Lead"
        return f"an agent, {at[2] if at else cwd}" if at or inside(root) or any(map(inside, trees)) else ""
    if re.match(r"python|bash$|sh$|workshop$", programs[0]):
        for at, word in enumerate(words):
            if PurePath(word).name == "workshop" and PurePath(word) != root and (at == 0 or "/" in word or words[at - 1] == "-m"):
                command = words[at + 1] if at + 1 < len(words) else ""
                return {"board": "the board", "tick": "a tick"}.get(command, f"`workshop {command}`")
    return ""


def put(path, data, like=None):
    """Writes the file whole or not at all, with the mode and time of `like`, as workshop tells old reports by their time."""
    spare = path.with_name(path.name + SPARE)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if os.path.lexists(spare):  # clear any old spare first: a plain "wb" open writes through a planted link
            spare.unlink()
        with open(spare, "xb", opener=lambda name, flags: os.open(name, flags, 0o600)) as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        if like:
            shutil.copystat(like, spare)
        os.replace(spare, path)
    except OSError as error:
        spare.unlink(missing_ok=True)
        raise Fault(f"{path}: can't be written: {error.strerror}") from error


def back_up(root, backup, found):
    entries = found["files"]
    backup.mkdir(mode=0o700, exist_ok=True)
    if (last := plain(root, MOVED)) is not None:
        put(backup / MOVED, last, root / MOVED)
    for entry in entries:
        source = root / entry["old"]
        data = source.read_bytes()
        if digest(data) != entry["old_sha256"]:
            raise Fault(f"{entry['old']}: changed while the script ran")
        put(backup / entry["old"], data, source)
    os.sync()
    size = next((entry["new_size"] for entry in entries if entry["old"] == EVENTS), 0)
    moving = {entry["old"] for entry in entries}
    here = [*saved(root), *matching(root, [f"runs/*/{new}" for new in found["others"]])]
    kept = [name for path in here if (name := str(path.relative_to(root))) not in moving]  # an undo tells these from the files made since
    put(backup / LIST, json.dumps(found | {"events_size": size, "kept": kept, "moved_sha256": "" if last is None else digest(last)}, indent=2).encode())
    os.sync()


def finish(root, backup, names):
    """Moves each file on the list that hasn't moved yet. It works from the copies, so a second run ends as one whole run does."""
    found = json.loads((backup / LIST).read_bytes())
    entries, merged = found["files"], found["merged"]
    for entry in entries:
        if not changes(entry) or entry["old"] == OTEL and not (root / OTEL).exists():  # one deleted since stays gone, as an old copy sends events twice
            continue
        copy, source, target = backup / entry["old"], root / entry["old"], root / entry["new"]
        now = {path: digest(path.read_bytes()) if path.exists() else "" for path in (source, target)}
        if now[target] != entry["new_sha256"] or source != target and now[source]:
            if now[source] != entry["old_sha256"] or source != target and now[target] not in ("", entry["new_sha256"]):
                raise Fault(f"{entry['old']}: changed since the move began. Its old content is {copy}")
            data = copy.read_bytes()
            if entry["old"] == OTEL:
                log = (backup / EVENTS).read_bytes()
                new = shifted(data, log, names.moved(EVENTS, log, found["from"], merged), forward(len(line_ends(log)) - 1, merged))
            elif same(entry["old"], WAITS):
                new = recounted(data, (backup / EVENTS).read_bytes(), merged)
            else:
                new = names.moved(entry["old"], data, entry["format"], merged)
            if digest(data) != entry["old_sha256"] or digest(new) != entry["new_sha256"]:
                raise Fault(f"{copy}: the copy or the tables changed since the move began")
            put(target, new, copy)
            if source != target:
                source.unlink()
    os.sync()
    put(root / MOVED, json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "backup": backup.name, "format": NEW_FORMAT}, indent=2).encode())
    os.sync()
    return sum(map(changes, entries))


def config_folders():
    """As `config_folders` in pipeline.py, which this can't import, as the swap renames that code."""
    home = Path.home() / ".config" / "workshop"
    given = [Path(os.environ.get("WORKSHOP_CONFIG", home / "config.toml")).expanduser().parent]
    return dict.fromkeys(given + [Path(os.environ.get(f"WORKSHOP_{kind.upper()}", home / kind)).expanduser() for kind in ("repos", "pipelines", "prompts")])


def print_config(tables):
    """Each old name in the config, for the person to change. It prints only names from the tables, as any other word can be a token."""
    news = tables["config"] | tables["fields"] | tables["steps"]
    old = re.compile(rf"""(["'])({either(news)})(?:\.md)?\1|(?<![\w-])({either(news)})(?=\s*[\].=])""")
    by_key = [(*pair.split("=", 1), new) for pair, new in tables["config_values"].items()]
    setting = re.compile(rf"""(?<![\w-])["']?({either({key for key, _, _ in by_key})})["']?[ \t]*=[ \t]*(\[[^\]]*\]|"[^"\n]*"|'[^'\n]*')""")
    pipelines = Path(os.environ.get("WORKSHOP_PIPELINES", "")).expanduser()
    for path in sorted({path for folder in config_folders() for path in folder.rglob("*") if path.suffix in (".toml", ".md") and path.is_file()}):
        files = tables["steps"] | (tables["config_files"] if path.suffix == ".toml" and (path.parent.name == "pipelines" or path.parent == pipelines) else {})
        if path.stem in files:
            say(f"Change by hand: {path}: its name becomes {files[path.stem]}{path.suffix}")
        lines = ["" if line.lstrip().startswith("#") else line for line in path.read_text(encoding="utf-8", errors="replace").split("\n")] if path.suffix == ".toml" else []
        found = [(number, f"`{word}` becomes `{news[word]}`") for number, line in enumerate(lines, 1) for word in dict.fromkeys(found[2] or found[3] for found in old.finditer(line))]
        for one in setting.finditer(text := "\n".join(lines)):
            found += [(text.count("\n", 0, one.start(2) + value.start()) + 1, f"`{was}` under `{key}` becomes `{new}`")
                      for key, was, new in by_key if key == one[1] for value in re.finditer(rf"""(["']){re.escape(was)}\1""", one[2])]
        for number, edit in dict.fromkeys(sorted(found, key=lambda one: one[0])):
            say(f"Change by hand: {path}:{number}: {edit}")


def print_others(root, names, moving, start):
    """Each other state file that holds an old name, which stays as it is."""
    tables = names.tables
    words = {row.saved.replace("=", ".").split(".")[-1] for row in names.saved["ROWS"]} - {"*"}
    if start == OLD_FORMAT:
        words |= {old for section in ("state", "states", "events", "steps", "files", "run_fields", "event_fields") for old in tables[section]}
    old = re.compile(rf'"(?:{either(words)})["#:|]' if words else r"(?!)")
    found = [path for path in root.rglob("*.json*") if path.relative_to(root).parts[0] != "runs" and not path.relative_to(root).parts[0].startswith((BACKUP, AFTER))]
    for path in sorted([*found, *(root / "runs").glob("*/*.json*")]):
        name = str(path.relative_to(root))
        if name in moving or name == MOVED or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as error:
            say(f"Left as it is: {name}: can't be read, so it can hold an old name: {error.strerror}")
            continue
        if old.search(text) or names.path.search(text) or names.other.search(text):
            say(f"Left as it is: {name}: it holds an old name")


def finished(root):
    """What `moved.json` says of the last move that ended, or nothing. The first move gave it no format."""
    if not (root / MOVED).exists():
        return {}
    done = typed(root / MOVED, {"format": MID_FORMAT} | typed(root / MOVED, parsed(root / MOVED)), at=str, backup=str)
    if type(done["format"]) is not int or done["format"] not in (MID_FORMAT, NEW_FORMAT):
        raise Fault(f"{root / MOVED}: it has format {done['format']!r}, which this script doesn't know", UNWRITTEN)
    return done


def is_moved(root):
    if (root / UNDO).exists():
        raise Fault(f"An undo was cut off. Finish the undo first, with --undo {typed(root / UNDO, parsed(root / UNDO), backup=str)['backup']} --apply.")
    if (done := finished(root)).get("format") == NEW_FORMAT:
        say(f"Moved at {done['at']}, so nothing changes. The old files are in {root / done['backup']}.")
        return True
    for backup in unfinished(root):
        if (at := backup / LIST).exists() and "format" not in typed(at, parsed(at)):
            raise Fault(f"The move to format 2 was cut off, and it can't be finished as a move to format 3. Undo it first: python3 {Path(__file__).resolve()} --undo {backup.name} --apply", UNWRITTEN)
    return False


def not_undone(root):
    return [backup for backup in sorted(root.glob(f"{BACKUP}*")) if not (backup / UNDONE).exists()]


def unfinished(root):
    """The backup of a move that was cut off. The one that `moved.json` names is whole, and after the move to format 3 so is each."""
    done = finished(root)
    return [] if done.get("format") == NEW_FORMAT else [backup for backup in not_undone(root) if backup.name != done.get("backup")]


def locks():
    """Why --apply would refuse until the last rename has merged. The code beside the script has to read format 3, and so has the code on the main branch."""
    wait = f"--apply waits until #1315 (Switch the saved files to the new names and drop the old) has merged and its code is here, with `FORMAT = {NEW_FORMAT}`."
    number = lambda text: int(found[1]) if (found := re.search(r"^FORMAT = (\d+)", text, re.MULTILINE)) else None
    store = CHECKOUT / CODE / "store.py"
    here = number(store.read_text(encoding="utf-8")) if store.is_file() else None
    found = [] if here == NEW_FORMAT else [f"  {store} has {f'format {here}' if here else 'no format'}. Once it has merged, run `workshop update`."]
    clean = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    try:
        asked = subprocess.run(["git", "-C", str(CHECKOUT), "show", f"refs/remotes/origin/main:{CODE}/store.py"], capture_output=True, encoding="utf-8", errors="replace", env=clean, timeout=30)
        there, error = number(asked.stdout) if not asked.returncode else None, asked.stderr.strip()
    except (OSError, subprocess.TimeoutExpired) as failed:
        there, error = None, str(failed)
    if there != NEW_FORMAT:
        found.append(f"  origin/main, as last fetched, has format {there}. Once it has merged, run `git fetch origin main`." if there else f"  git can't say which format origin/main has: {error or 'no answer'}")
    return [wait, *found] if found else []


def new_backup(root):
    name = f"{BACKUP}{time.strftime('%Y%m%d-%H%M%S')}"
    return next(path for end in itertools.chain([""], (f"-{n}" for n in itertools.count(2))) if not (path := root / (name + end)).exists())


def move(root, names, apply):
    backup = next(iter(unfinished(root)), None) or new_backup(root)
    begun = (backup / LIST).exists()
    if not apply:
        say(*(locks() or ["The code is ready, so the lock on --apply is off."]))
    if found := running(root):
        say("Stop these before --apply:", *(f"  {one}" for one in found))
        if apply:
            return 1
    if begun and not apply:
        say(f"A move was cut off. Run it again with --apply to finish it. The old files are in {backup}.")
        return 0
    if not begun:
        print_config(names.tables)  # ahead of the plan, as a file that stops it hides no edit
        found = plan(root, names)
        print_others(root, names, {entry["old"] for entry in found["files"]}, found["from"])
        if not apply:
            say(f"Would change {sum(map(changes, found['files']))} files.")
            return 0
        try:
            back_up(root, backup, found)
        except (OSError, Fault) as error:
            raise Fault(*said(error), "No old file has changed.") from error
    try:
        count = finish(root, backup, names)
    except (OSError, Fault) as error:
        raise Fault(*said(error), f"The move isn't whole. Run it again with --apply to finish it. The old files are in {backup}.") from error
    say(f"Moved {count} files. The old ones are in {backup}.")
    return 0


def parsed(path):
    try:
        return json.loads(path.read_bytes())
    except (OSError, ValueError, RecursionError) as error:
        raise Fault(f"{path}: can't be read: {error}", UNWRITTEN) from error


def typed(where, found, /, **kinds):
    """The same dict, once each of these fields is there with its type."""
    if not isinstance(found, dict):
        raise Fault(f"{where}: it holds a wrong type", UNWRITTEN)
    if wrong := [name for name, kind in kinds.items() if type(found.get(name)) is not kind]:
        raise Fault(f"{where}: `{wrong[0]}` is missing or has a wrong type, so it's no use", UNWRITTEN)
    return found


def is_ours(name):
    """Whether a move writes to such a path, so that no list leads out of the state folder."""
    known = any(same(name, pattern) for pattern in (RUNS, "runs/*/*.md", "runs/*/*.json", *STATES, EVENTS, OTEL, WAITS))
    return known and str(PurePath(name)) == name and ".." not in PurePath(name).parts and "\0" not in name


def read_list(backup):
    """The list of a move. That of the first move has no format, no pairs, no new names of other files and no copy of an older `moved.json`."""
    at = backup / LIST
    first = {"format": MID_FORMAT, "from": OLD_FORMAT, "merged": [], "others": [], "moved_sha256": ""}
    found = typed(at, first | typed(at, parsed(at)), events_size=int, files=list, kept=list, merged=list, others=list, moved_sha256=str, **{"format": int, "from": int})
    if not all(isinstance(pair, list) and len(pair) == 3 and all(type(line) is int for line in pair) and 0 <= pair[0] < pair[1] and pair[2] in pair[:2] for pair in found["merged"]):
        raise Fault(f"{at}: `merged` holds a wrong type", UNWRITTEN)
    for entry in found["files"]:
        typed(f"{at}: an entry of `files`", entry, old=str, new=str, old_sha256=str, new_sha256=str, new_size=int)
        old, new = entry["old"], entry["new"]
        if not (is_ours(old) and is_ours(new) and PurePath(old).parent == PurePath(new).parent and (old == new or old.startswith("runs/"))):
            raise Fault(f"{at}: {old} -> {new} is no path that a move writes", UNWRITTEN)
    if not all(isinstance(name, str) for name in found["kept"]):
        raise Fault(f"{at}: `kept` holds a wrong type", UNWRITTEN)
    if not all(isinstance(name, str) and re.fullmatch(r"[\w-]+\.json", name) for name in found["others"]):
        raise Fault(f"{at}: `others` holds what is no name of a file", UNWRITTEN)
    if twice := [name for name, count in Counter(name for entry in found["files"] for name in {entry["old"], entry["new"]}).items() if count > 1]:
        raise Fault(f"{at}: {twice[0]} is there twice", UNWRITTEN)
    if found["events_size"] != next((entry["new_size"] for entry in found["files"] if entry["old"] == EVENTS), 0):
        raise Fault(f"{at}: `events_size` isn't the size that `files` gives {EVENTS}", UNWRITTEN)
    return found


def spot(path, data):
    """Where to save this: the path, or one beside it where a cut-off undo saved something else there."""
    names = itertools.chain([path], (path.with_name(f"{path.name}.{n}") for n in itertools.count(2)))
    return next(one for one in names if not one.exists() or one.read_bytes() == data)


class Undo:
    """What an undo does, worked out from what is there before the first write. So a second run ends as one whole undo does."""

    def __init__(self, root, backup, mark):
        self.root, self.backup, self.mark, self.listed = root, backup, mark, read_list(backup)
        self.whole = finished(root).get("backup") == backup.name  # False after a move that was cut off
        self.turn = None  # how places move, where the undo takes merged pairs apart
        self.after = root / backup.name.replace(BACKUP, AFTER, 1)
        self.entries, self.copies = {entry["old"]: entry for entry in self.listed["files"]}, {}
        self.saves, self.steps, self.said, self.count = [], [], [], 0
        self.log, self.sends, self.waits = None, (b"", b""), {}  # each before and after the undo
        faults = [f"{self.after}: it's a link"] if self.after.is_symlink() else []
        last_moved(backup, self.listed)
        runs = [name for name in self.entries if same(name, RUNS)]
        others = [name for name in self.entries if name not in (*runs, EVENTS, OTEL) and not same(name, WAITS)]
        files = lambda names: [functools.partial(self.file, name) for name in names]
        for parts in ([functools.partial(self.copy, name) for name in self.entries], [self.events, self.places, self.counts, *files(others), self.since, *files(runs)]):
            for part in parts:
                try:
                    part()
                except Fault as fault:
                    faults += fault.args
            if faults:
                raise Fault(*faults, UNWRITTEN)

    def copy(self, name):
        data = plain(self.backup, name)
        if data is None or digest(data) != self.entries[name]["old_sha256"]:
            raise Fault(f"{self.backup / name}: the copy is {'missing' if data is None else 'damaged'}")
        self.copies[name] = data

    def save(self, name, data, why, to=""):
        path = spot(self.after / (to or name), data)
        self.saves.append((path, data, self.root / name))
        self.said.append(f"{name}: {why} Saved first, in {path}.")

    def step(self, name, seen, data, like=None):
        """Gives the file this content, or removes it where that is None."""
        if data != seen:
            self.steps.append((name, seen, data, like))

    def back(self, old, new=""):
        self.count += 1
        self.said.append(f"Put back: {new} -> {old}" if new not in ("", old) else f"Put back: {old}")

    def file(self, old):
        entry, copy = self.entries[old], self.copies[old]
        new = entry["new"]
        at_old, at_new = plain(self.root, old), plain(self.root, new)
        if at_old == copy and (old == new or at_new is None):  # it never moved, or it's back
            return
        self.back(old, new)
        if at_new is None:
            if at_old != copy:
                self.said.append(f"{new}: gone since the move.")
        elif at_new != copy and digest(at_new) != entry["new_sha256"]:
            self.save(new, at_new, "changed since the move.")
        if old != new and at_old not in (None, copy):
            self.save(old, at_old, "made since the move, under an old name.")
        self.step(old, at_old, copy, self.backup / old)
        if old != new:
            self.step(new, at_new, None)

    def is_back(self, now):
        """Whether a cut-off undo has put the log back. The longer of the two that fit tells, as one can start with the other."""
        if not self.mark:
            return False
        fits = [name for name in ("before", "after") if digest(now[:self.mark[f"{name}_size"]]) == self.mark[f"{name}_sha256"]]
        return max(fits, key=lambda name: self.mark[f"{name}_size"], default="") == "after"

    def events(self):
        now, copy, entry = plain(self.root, EVENTS), self.copies.get(EVENTS), self.entries.get(EVENTS)
        size, then = self.listed["events_size"], now
        moved = now is not None and (entry is None or digest(now[:size]) == entry["new_sha256"])
        if not self.is_back(now or b""):
            if entry is None or moved and copy == now[:size]:  # the move had nothing to change in it
                then = copy if self.whole else now
            elif now is None or moved or not now.startswith(copy):
                then = copy
        self.log = now or b"", then or b""
        if then == now:
            return
        if moved and self.listed["merged"]:
            self.turn = backward(len(line_ends(copy)) - 1, self.listed["merged"])
        self.back(EVENTS)
        gained = len(line_ends(now[size:] if moved else now or b"")) - (1 if moved else len(line_ends(copy)))
        if now is None:
            self.said.append(f"{EVENTS}: gone since the move.")
        elif not moved:
            self.save(EVENTS, now, f"changed since the move. Lines gained: {gained}. The places in {OTEL} go by the count of lines, so they can be off.")
        elif gained:
            self.save(EVENTS, now[size:], f"lines gained since the move, which go: {gained}.", NEW_LINES)
        else:
            self.said.append(f"{EVENTS}: lines gained since the move: 0.")
        self.step(EVENTS, now, then, self.backup / EVENTS)

    def places(self):
        """The old `otel.json` goes back only where nothing went out since. Any other stays, with its places corrected."""
        now, entry = plain(self.root, OTEL), self.entries.get(OTEL)
        if self.log is None:  # the log can't be read, which is named already
            return
        if now is None:
            if entry:
                self.said.append(f"{OTEL}: deleted since the move. It stays gone, as an old copy sends events twice.")
            return
        unsent = entry and digest(now) in (entry["old_sha256"], entry["new_sha256"])
        if self.is_back(self.log[0]) and digest(now) == self.mark["otel_sha256"]:
            then = self.mark["otel"].encode("utf-8", "surrogateescape")
        else:
            then = self.copies[OTEL] if unsent else self.unsent(now, shifted(now, *self.log, self.turn)) if self.turn else shifted(now, *self.log)
        self.sends = now, then
        if then != now:
            self.back(OTEL)
            if not unsent:
                self.save(OTEL, now, "made or changed since the move, so it stays, with its places corrected.")
            self.step(OTEL, now, then, (self.backup if unsent else self.root) / OTEL)

    def unsent(self, now, then):
        """A place that hasn't moved since goes back to where it was. One between the lines of a pair can't be told from its place in the new log."""
        old, new, log = sends(self.copies.get(OTEL)), sends(now), self.copies[EVENTS]
        if not (old and new and old["id"] == new["id"]):
            return then
        gave = sends(shifted(self.copies[OTEL], log, self.log[0], forward(len(line_ends(log)) - 1, self.listed["merged"])))
        same_places = {name: old[name] for name in PLACES if new[name] == gave[name]}
        return json.dumps(sends(then) | same_places, indent=2).encode() if same_places else then

    def counts(self):
        """Each `wait-*.json` that is there stays, with its count corrected. One that hasn't changed since the move goes back as it was."""
        if self.log is None:  # the log can't be read, which is named already
            return
        for path in matching(self.root, [WAITS]):
            now, entry = plain(self.root, name := path.name), self.entries.get(name)
            unused = entry and (digest(now) == entry["new_sha256"] or not self.whole and digest(now) == entry["old_sha256"])
            marked = self.mark["waits"].get(name) if self.is_back(self.log[0]) else None
            if marked and digest(now) == marked[0]:
                then = marked[1].encode("utf-8", "surrogateescape")
            elif unused:
                then = self.copies[name]
            else:
                then = now if self.log[0] == self.log[1] else recounted(now, self.log[1], self.listed["merged"] if self.turn else [], True)
            if then != now:
                self.waits[name] = digest(now), then.decode("utf-8", "surrogateescape")
                self.back(name)
                if not unused:
                    self.save(name, now, "made or changed since the move, so it stays, with its count of events corrected.")
                self.step(name, now, then, (self.backup if unused else self.root) / name)

    def since(self):
        """What came after the move. The old workshop refuses a run in another format, so that one goes. It would misread any other state file with new names."""
        known = {*self.listed["kept"], *(name for entry in self.listed["files"] for name in (entry["old"], entry["new"])), EVENTS}
        news = [*(f"runs/*/{new}" for new in self.listed["others"]), *STATES] if self.listed["format"] == NEW_FORMAT else []
        made = [*saved(self.root), *matching(self.root, news)]
        for name in (name for path in made if (name := str(path.relative_to(self.root))) not in known):
            if name.endswith(".md"):
                self.said.append(f"{name}: made since the move. It stays.")
                continue
            data = plain(self.root, name)
            try:
                run = json.loads(data)
            except (ValueError, RecursionError):  # the old workshop can't read it either
                run = None
            number = run.get("format", OLD_FORMAT) if isinstance(run, dict) and same(name, RUNS) else None
            if type(number) is int and number == self.listed["from"]:
                self.said.append(f"{name}: made since the move, in the old format. It stays.")
            else:
                self.save(name, data, "made since the move, and the old workshop can't read it, so it goes.")
                self.step(name, data, None)

    def write(self):
        """The mark goes first, then what would be lost, then the files. The run files go last, as the old workshop refuses them until then."""
        if not self.is_back(self.log[0]):
            (before, after), (sent, then) = self.log, self.sends
            mark = {"backup": self.backup.name, "before_size": len(before), "before_sha256": digest(before), "after_size": len(after), "after_sha256": digest(after),
                    "otel_sha256": digest(sent), "otel": then.decode("utf-8", "surrogateescape"), "waits": self.waits}
            put(self.root / UNDO, json.dumps(mark, indent=2).encode())
            os.sync()
        if self.saves:
            self.after.mkdir(mode=0o700, exist_ok=True)
        for path, data, like in self.saves:
            put(path, data, like)
        os.sync()
        for name, seen, data, like in self.steps:
            if plain(self.root, name) != seen:
                raise Fault(f"{name}: changed while the script ran")
            if data is None:
                (self.root / name).unlink()
            else:
                put(self.root / name, data, like)
            if name in (EVENTS, OTEL):
                os.sync()
        os.sync()


def last_moved(backup, listed):
    """The `moved.json` of the move before this one, or None where this was the first."""
    if not listed["moved_sha256"]:
        return None
    data = plain(backup, MOVED)
    if data is None or digest(data) != listed["moved_sha256"]:
        raise Fault(f"{backup / MOVED}: the copy is {'missing' if data is None else 'damaged'}", UNWRITTEN)
    return data


def end_undo(root, backup):
    """The mark goes last, so that --apply refuses until then."""
    listed = read_list(backup)
    last = last_moved(backup, listed)
    for name in {MOVED, *(name for entry in listed["files"] for name in (entry["old"], entry["new"]))}:
        if os.path.lexists(spare := root / (name + SPARE)):  # a cut-off write left it
            spare.unlink()
    put(backup / UNDONE, json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, indent=2).encode())
    os.sync()
    if last is None:
        (root / MOVED).unlink(missing_ok=True)
    else:
        put(root / MOVED, last, backup / MOVED)
    os.sync()
    (root / UNDO).unlink(missing_ok=True)
    os.sync()


def chosen(root, given):
    path = Path(given).expanduser() if "/" in given else root / given
    if path.parent.resolve() != root.resolve() or not path.name.startswith(BACKUP) or path.is_symlink() or not path.is_dir():
        raise Fault(f"{given}: it's no backup of a move in {root}", UNWRITTEN)
    return root / path.name


def nothing_to_undo(root, backup):
    """Says why, where that is so. It refuses a backup that isn't from the last move."""
    if (root / UNDO).exists():
        if (last := typed(root / UNDO, parsed(root / UNDO), backup=str)["backup"]) != backup.name:
            raise Fault(f"The undo of another backup was cut off. Finish the undo first, with --undo {last} --apply.")
        return False
    cut = unfinished(root)
    is_last = backup in cut or (backup / UNDONE).exists() and (backup / MOVED).exists() and plain(backup, MOVED) == plain(root, MOVED)
    last = next((one.name for one in cut if (one / LIST).exists()), "") or ("" if is_last else finished(root).get("backup", ""))
    if last and last != backup.name:
        raise Fault(f"{backup.name}: it isn't from the last move, which is {last}", UNWRITTEN)
    if not last:
        say(f"The undo of {backup.name} is done, so nothing changes." if (backup / UNDONE).exists() else
            f"The move of {backup.name} was cut off before it changed a file, so there is nothing to put back.")
    return not last


def undo(root, backup, apply):
    if found := running(root):
        say("Stop these before --apply:", *(f"  {one}" for one in found))
        if apply:
            return 1
    sums = {"before_size": int, "before_sha256": str, "after_size": int, "after_sha256": str, "otel_sha256": str, "otel": str, "waits": dict}
    mark = typed(root / UNDO, {"waits": {}} | typed(root / UNDO, parsed(root / UNDO)), **sums) if (root / UNDO).exists() else None
    todo = None if mark and (backup / UNDONE).exists() else Undo(root, backup, mark)  # with both, each file is back, and only the marks are left
    say(*(todo.said if todo else ["Each file is back. Only the marks of the undo are left to clear."]))
    count = todo.count if todo else 0
    if not apply:
        say(f"Would put back {count} files.")
        return 0
    try:
        if todo:
            todo.write()
        end_undo(root, backup)
    except (OSError, Fault) as error:
        raise Fault(*said(error), f"The undo isn't whole. Run it again, with --undo {backup.name} --apply, to finish it.") from error
    say(f"Put back {count} files. The backup stays in {backup}.", "Put the old code and config back before you start workshop.")
    return 0


@contextlib.contextmanager
def alone(root):
    """Holds the lock of workshop, and that of a send where its file is there, as a send runs outside the first."""
    sending = root / "otel.lock"
    with (root / "lock").open("a") as lock, sending.open("rb") if sending.exists() else contextlib.nullcontext() as sends:
        for one in filter(None, (lock, sends)):
            try:
                fcntl.flock(one, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Fault(f"Another process has the lock, {one.name}, so nothing is written.") from None
        yield


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--undo", metavar="BACKUP", help="the backup of the last move, as a path or its bare name")
    args = parser.parse_args(argv)
    root = Path(os.environ.get("XDG_STATE_HOME", "~/.local/state")).expanduser() / "workshop"
    if not root.is_dir():
        say(f"No workshop state at {root}, so there is nothing to move.")
        return 0
    try:
        if args.undo is not None:
            backup = chosen(root, args.undo)
            if nothing_to_undo(root, backup):  # ahead of the lock, as for a move
                return 0
            with alone(root) if args.apply else contextlib.nullcontext():
                return 0 if nothing_to_undo(root, backup) else undo(root, backup, args.apply)
        if is_moved(root):  # ahead of the lock, which workshop takes again once it runs on the moved files
            return 0
        if args.apply and (found := locks()):  # ahead of the lock file, as this writes nothing at all
            say(*found, UNWRITTEN)
            return 1
        names = Names(root, load(TABLES))
        if not args.apply:
            return move(root, names, False)
        with alone(root):
            return 0 if is_moved(root) else move(root, names, True)
    except (Fault, OSError) as stop:
        say(*said(stop))
        return 1


if __name__ == "__main__":
    sys.exit(main())
