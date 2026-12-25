#!/usr/bin/env python3
"""Moves saved runs and events to the new names, by the `saved` tables in rename/. docs/reference/run-files.md says when to run it.

Usage: move_state.py [--apply]

With no --apply it prints each change and writes nothing.
"""

import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
from collections import Counter
from pathlib import Path, PurePath

TABLES = Path(__file__).resolve().parent / "rename"
SECTIONS = ("state", "states", "your_turn", "events", "marks", "added", "steps", "files", "fields", "run_fields", "event_fields", "roles", "config")
PROC = Path("/proc")
TIMERS = ("workshop-tick.timer", "workshop-sample.timer")
OLD_FORMAT, NEW_FORMAT = 1, 2
EVENTS, LIST, MOVED, BACKUP, SPARE = "events.jsonl", "list.json", "moved.json", "before-move-", ".move-tmp"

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
    """Why the move stops, in words for the person. Each argument is one line."""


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


class Names:
    """How saved content moves. It reads and writes no file."""

    def __init__(self, root, tables):
        self.tables, self.steps = tables, tables["steps"]
        stems = self.stems = self.steps | tables["files"]
        shape = rf"((?:stale-\d+\.)?(?:prompt-|premise-|held-)?)({either(stems)})((?:-(?:\d+|\*))?\.md)"
        self.file = re.compile(shape)
        self.start = re.compile(rf"({either(self.steps)})(?![\w-])")
        roots = {str(root), str(root.resolve())}
        roots |= {f"~/{PurePath(one).relative_to(Path.home())}" for one in roots if PurePath(one).is_relative_to(Path.home())}
        self.path = re.compile(rf"((?:{either(roots)})/runs/[^/\n]+/){shape}(?![\w-]|\.\w)")

    def paths(self, text):
        return self.path.sub(lambda found: found[1] + found[2] + self.stems[found[3]] + found[4], text)

    def file_name(self, name):
        found = self.file.fullmatch(name)
        return found[1] + self.stems[found[2]] + found[3] if found else name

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
        if not isinstance(old, dict):
            raise Fault("it isn't a run")
        if type(known := old.get("format", OLD_FORMAT)) is not int or known != OLD_FORMAT:
            raise Fault(f"it has run format {known!r}, which this script doesn't know")
        (field,), fields = self.tables["state"], self.tables["state"] | self.tables["run_fields"]
        new = {"format": NEW_FORMAT}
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
        return rekeyed(new, lambda key: fields.get(key, key))

    def event(self, old):
        kind, new = old.get("type"), {}
        for key, value in old.items():
            if key == "type":
                new[key] = self.tables["events"].get(value, value)
            elif key == "step" and kind == "spent" and value in self.tables["roles"]:
                new[key] = self.tables["roles"][value]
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

    def events(self, data):
        lines = data.split(b"\n")
        for number, line in enumerate(lines, 1):
            if not line.strip():
                continue
            try:
                old = json.loads(line)
                if not isinstance(old, dict):
                    raise Fault("it isn't an event")
                new = self.event(old)
            except (TypeError, ValueError, Fault) as error:
                raise Fault(f"line {number}: {error}") from error
            if new != old:
                lines[number - 1] = json.dumps(new).encode()
        return b"\n".join(lines)

    def moved(self, name, data):
        """The new content of the file with this path in the state folder."""
        try:
            if name == EVENTS:
                return self.events(data)
            if name.endswith(".json"):
                return json.dumps(self.run(json.loads(data)), indent=2).encode()
            return self.paths(data.decode("utf-8", "surrogateescape")).encode("utf-8", "surrogateescape")
        except (TypeError, ValueError, Fault) as error:
            raise Fault(f"{name}: can't be read: {error}") from error


def saved(root):
    """Each file the move can change. A run file goes first, as its new format stops an older workshop from running on a part of the move."""
    runs = root / "runs"
    reports = [path for folder in sorted(runs.glob("*")) if folder.is_dir() for path in sorted(folder.glob("*.md"))]
    return [*sorted(runs.glob("*.json")), *reports, *([root / EVENTS] if (root / EVENTS).exists() else [])]


def values(value, at=""):
    if isinstance(value, (dict, list)) and value:
        for key, item in value.items() if isinstance(value, dict) else enumerate(value):
            yield from values(item, f"{at}.{key}" if at else str(key))
    else:
        yield f"{at}: {json.dumps(value)}"


def differences(name, old, new):
    """The lines that differ, or for JSON the fields."""
    pairs = enumerate(zip(old.split(b"\n"), new.split(b"\n")), 1) if not name.endswith(".json") else [(0, (old, new))]
    for number, (was, now) in pairs:
        if was != now:
            say(f"{name}:{number}" if number else name)
            before, after = ([line.decode("utf-8", "replace")] if name.endswith(".md") else list(values(json.loads(line))) for line in (was, now))
            held, holds = set(before), set(after)
            say(*(f"- {line}" for line in before if line not in holds), *(f"+ {line}" for line in after if line not in held))


def plan(root, names):
    """What to move, printed as it's found. Nothing is written, and one file it can't move stops it all."""
    entries, faults = [], []
    for path in saved(root):
        name = str(path.relative_to(root))
        try:
            if path.is_symlink() or path.parent.is_symlink() or not path.is_file():
                raise Fault(f"{name}: can't be read: it or its folder is a link, or it's no plain file")
            old = path.read_bytes()
            new = names.moved(name, old)
        except OSError as error:
            faults.append(f"{name}: can't be read: {error.strerror}")
            continue
        except Fault as fault:
            faults.append(str(fault))
            continue
        to = str(PurePath(name).with_name(names.file_name(path.name)))
        if to != name and os.path.lexists(root / to):
            faults.append(f"{name} -> {to}: {to} is already there")
        if to != name or new != old:
            entries.append({"old": name, "new": to, "old_sha256": digest(old), "new_sha256": digest(new), "new_size": len(new)})
            differences(name, old, new)
            if to != name:
                say(f"{name} -> {to}")
    faults += [f"{to}: two files take this name" for to, count in Counter(entry["new"] for entry in entries).items() if count > 1]
    if faults:
        raise Fault(*faults, "Nothing is written.")
    return entries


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
        if inside(root / "lead") or at and at[1] == "lead" or "Lead" in (after for flag, after in zip(words, words[1:]) if flag == "--name"):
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


def back_up(root, backup, entries):
    backup.mkdir(mode=0o700, exist_ok=True)
    for entry in entries:
        source = root / entry["old"]
        data = source.read_bytes()
        if digest(data) != entry["old_sha256"]:
            raise Fault(f"{entry['old']}: changed while the script ran")
        put(backup / entry["old"], data, source)
    os.sync()
    log = root / EVENTS
    size = next((entry["new_size"] for entry in entries if entry["old"] == EVENTS), log.stat().st_size if log.exists() else 0)
    put(backup / LIST, json.dumps({"events_size": size, "files": entries}, indent=2).encode())
    os.sync()


def finish(root, backup, names):
    """Moves each file on the list that hasn't moved yet. It works from the copies, so a second run ends as one whole run does."""
    entries = json.loads((backup / LIST).read_bytes())["files"]
    for entry in entries:
        copy, source, target = backup / entry["old"], root / entry["old"], root / entry["new"]
        now = {path: digest(path.read_bytes()) if path.exists() else "" for path in (source, target)}
        if now[target] != entry["new_sha256"] or source != target and now[source]:
            if now[source] != entry["old_sha256"] or source != target and now[target] not in ("", entry["new_sha256"]):
                raise Fault(f"{entry['old']}: changed since the move began. Its old content is {copy}")
            data = copy.read_bytes()
            new = names.moved(entry["old"], data)
            if digest(data) != entry["old_sha256"] or digest(new) != entry["new_sha256"]:
                raise Fault(f"{copy}: the copy or the tables changed since the move began")
            put(target, new, copy)
            if source != target:
                source.unlink()
    os.sync()
    put(root / MOVED, json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "backup": backup.name}, indent=2).encode())
    os.sync()
    return len(entries)


def config_folders():
    """As `config_folders` in pipeline.py, which this can't import, as the swap renames that code."""
    home = Path.home() / ".config" / "workshop"
    given = [Path(os.environ.get("WORKSHOP_CONFIG", home / "config.toml")).expanduser().parent]
    return dict.fromkeys(given + [Path(os.environ.get(f"WORKSHOP_{kind.upper()}", home / kind)).expanduser() for kind in ("repos", "pipelines", "prompts")])


def print_config(tables):
    """Each old name in the config, for the person to change."""
    news = tables["config"] | tables["fields"] | tables["steps"]
    old = re.compile(rf"""(["'])({either(news)})(?:\.md)?\1|(?<![\w-])({either(news)})(?=\s*[\].=])""")
    for path in sorted({path for folder in config_folders() for path in folder.rglob("*") if path.suffix in (".toml", ".md") and path.is_file()}):
        if path.stem in tables["steps"]:
            say(f"Change by hand: {path}: its name becomes {tables['steps'][path.stem]}{path.suffix}")
        for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines() if path.suffix == ".toml" else [], 1):
            if not line.lstrip().startswith("#"):
                for word in dict.fromkeys(found[2] or found[3] for found in old.finditer(line)):
                    say(f"Change by hand: {path}:{number}: `{word}` becomes `{news[word]}`")


def print_others(root, names):
    """Each other state file that holds an old name, which stays as it is."""
    tables = names.tables
    words = {old for section in ("state", "states", "events", "steps", "files", "run_fields", "event_fields") for old in tables[section]}
    old = re.compile(rf'"(?:{either(words)})["#:|]')
    found = [path for path in root.rglob("*.json*") if path.relative_to(root).parts[0] != "runs" and not path.relative_to(root).parts[0].startswith(BACKUP)]
    for path in sorted([*found, *(root / "runs").glob("*/*.json*")]):
        name = str(path.relative_to(root))
        if name in (EVENTS, MOVED) or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as error:
            say(f"Left as it is: {name}: can't be read, so it can hold an old name: {error.strerror}")
            continue
        if old.search(text) or names.path.search(text):
            say(f"Left as it is: {name}: it holds an old name")


def is_moved(root):
    if not (root / MOVED).exists():
        return False
    done = json.loads((root / MOVED).read_bytes())
    say(f"Moved at {done['at']}, so nothing changes. The old files are in {root / done['backup']}.")
    return True


def move(root, names, apply):
    backup = next(iter(sorted(root.glob(f"{BACKUP}*"))), root / f"{BACKUP}{time.strftime('%Y%m%d-%H%M%S')}")
    begun = (backup / LIST).exists()
    if found := running(root):
        say("Stop these before --apply:", *(f"  {one}" for one in found))
        if apply:
            return 1
    if begun and not apply:
        say(f"A move was cut off. Run it again with --apply to finish it. The old files are in {backup}.")
        return 0
    if not begun:
        entries = plan(root, names)
        print_config(names.tables)
        print_others(root, names)
        if not apply:
            say(f"Would change {len(entries)} files.")
            return 0
        try:
            back_up(root, backup, entries)
        except (OSError, Fault) as error:
            raise Fault(*said(error), "No old file has changed.") from error
    try:
        count = finish(root, backup, names)
    except (OSError, Fault) as error:
        raise Fault(*said(error), f"The move isn't whole. Run it again with --apply to finish it. The old files are in {backup}.") from error
    say(f"Moved {count} files. The old ones are in {backup}.")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    root = Path(os.environ.get("XDG_STATE_HOME", "~/.local/state")).expanduser() / "workshop"
    if not root.is_dir():
        say(f"No workshop state at {root}, so there is nothing to move.")
        return 0
    try:
        if is_moved(root):  # ahead of the lock, which workshop takes again once it runs on the moved files
            return 0
        names = Names(root, load(TABLES))
        if not args.apply:
            return move(root, names, False)
        with (root / "lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Fault(f"Another process has the lock, {root / 'lock'}, so nothing is written.") from None
            return 0 if is_moved(root) else move(root, names, True)
    except (Fault, OSError) as stop:
        say(*said(stop))
        return 1


if __name__ == "__main__":
    sys.exit(main())
